import json
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from .gateway import QUERIES
from .server import create_app, RateBudget

A="test-project-token-A-0001"
B="test-project-token-B-0002"

def conn(items):return {"edges":[{"node":i} for i in items]}

class Provider:
    def __init__(self):self.calls=[];self.services={"A":[{"id":"svc-A","name":"demo"}],"B":[{"id":"svc-B","name":"other"}]};self.multiple=False;self.deny=False
    def __call__(self,request):
        assert request.url==httpx.URL("https://backboard.railway.com/graphql/v2")
        assert "authorization" not in request.headers
        token=request.headers.get("project-access-token")
        if token not in (A,B) or self.deny:return httpx.Response(403,json={"error":"denied"})
        tenant=token[-6:-5] # use explicit identity
        tenant="A" if token==A else "B"
        payload=json.loads(request.content); q=payload["query"]; v=payload["variables"]
        op=next(k for k,x in QUERIES.items() if q==x); self.calls.append((tenant,op,v))
        pid,eid,sid="project-"+tenant,"env-"+tenant,"svc-"+tenant
        if op=="scope":result={"projectToken":{"projectId":pid,"environmentId":eid}}
        elif op=="project":
            assert v["id"]==pid
            envs=[{"id":eid,"name":"production"}]+([{"id":"env-2","name":"staging"}] if self.multiple else [])
            result={"project":{"id":pid,"name":"Project "+tenant,"services":conn(self.services[tenant]),"environments":conn(envs)}}
        elif op=="create":
            assert v["input"]["projectId"]==pid
            s={"id":"created-"+tenant,"name":v["input"]["name"]}; self.services[tenant].append(s);result={"serviceCreate":s}
        elif op=="instance":
            assert v=={"serviceId":sid,"environmentId":eid}
            result={"serviceInstance":{"serviceName":"demo","latestDeployment":{"id":"current-"+tenant,"status":"SUCCESS"}}}
        elif op=="deployments":
            assert v["input"]=={"projectId":pid,"environmentId":eid,"serviceId":sid}
            result={"deployments":conn([{"id":"current-"+tenant,"status":"SUCCESS"},{"id":"old-"+tenant,"status":"REMOVED"}])}
        elif op=="domains":
            assert v=={"projectId":pid,"serviceId":sid,"environmentId":eid}
            result={"domains":{"serviceDomains":[]}}
        elif op=="domain":
            assert v["input"]["serviceId"]==sid
            result={"serviceDomainCreate":{"id":"domain-"+tenant,"domain":"example.up.railway.app"}}
        elif op in {"logs","build_logs"}:
            assert v["deploymentId"]=="current-"+tenant
            result={("deploymentLogs" if op=="logs" else "buildLogs"):[{"timestamp":"now","message":"log "+token,"severity":"info"}]}
        elif op=="redeploy":result={"serviceInstanceRedeploy":True}
        elif op=="rollback":
            assert v["id"]=="old-"+tenant
            result={"deploymentRollback":{"id":"rollback-"+tenant}}
        return httpx.Response(200,json={"data":result})

class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.provider=Provider()
        self.client=TestClient(create_app(Path(self.tmp.name),httpx.MockTransport(self.provider),blocked={"blocked-project"}),base_url="https://testserver")
        self.client.__enter__()
    def tearDown(self):self.client.__exit__(None,None,None);self.tmp.cleanup()
    def call(self,op,token=A,**kwargs):
        return self.client.post("/live-api",headers={"Origin":"https://testserver","X-MiniCloud-Project-Token":token},json={"operation":op,**kwargs})
    def test_disconnect_scope(self):
        self.assertEqual(self.call("connect").json()["data"]["project"]["id"],"project-A")
        self.assertEqual(self.call("connect",B).json()["data"]["project"]["id"],"project-B")
    def test_missing_and_cross_origin(self):
        self.assertEqual(self.client.post("/live-api",json={"operation":"connect"}).status_code,403)
        self.assertEqual(self.call("connect","invalid").status_code,401)
        self.assertEqual(self.call("connect","invalid-token-01234567").status_code,403)
    def test_create_scoped_and_confirmed(self):
        self.assertEqual(self.call("create",name="api",repo="owner/repo").status_code,400)
        self.assertFalse(any(op=="create" for _,op,_ in self.provider.calls))
        self.assertEqual(self.call("create",name="api",repo="owner/repo",confirmed=True).json()["data"]["service"]["id"],"created-A")
        self.assertEqual(self.call("create",name="api",repo="owner/repo",confirmed=True).status_code,409)
    def test_dedicated_project_required(self):
        self.provider.multiple=True
        self.assertEqual(self.call("create",name="api",repo="owner/repo",confirmed=True).status_code,400)
    def test_cross_tenant_ids(self):
        self.assertEqual(self.call("detail",service_id="svc-B").status_code,404)
        self.assertEqual(self.call("logs",service_id="svc-A",deployment_id="current-B").status_code,404)
        self.assertEqual(self.call("rollback",service_id="svc-A",deployment_id="old-B",confirmed=True).status_code,404)
        self.assertFalse(any(op in ("logs","rollback") for _,op,_ in self.provider.calls))
    def test_detail_and_logs(self):
        self.assertEqual(self.call("detail",service_id="svc-A").json()["data"]["deployments"][0]["id"],"current-A")
        for op in ("logs","build_logs"):
            data=self.call(op,service_id="svc-A",deployment_id="current-A").json()["data"]
            self.assertEqual(data["logs"][0]["message"],"log [redacted]")
    def test_mutations(self):
        self.assertEqual(self.call("domain",service_id="svc-A",confirmed=True,port=8080).json()["data"]["domain"]["domain"],"example.up.railway.app")
        self.assertEqual(self.call("redeploy",service_id="svc-A",confirmed=True).status_code,200)
        self.assertEqual(self.call("rollback",service_id="svc-A",deployment_id="old-A",confirmed=True).json()["data"]["result"]["id"],"rollback-A")
    def test_reject_arbitrary_graphql(self):
        self.assertEqual(self.call("connect",query="mutation { projectDelete }").status_code,400)
        self.assertEqual(self.call("arbitrary").status_code,400)
    def test_provider_denial(self):
        self.provider.deny=True
        result=self.call("connect")
        self.assertEqual(result.status_code,403)
        self.assertNotIn(A,result.text)
    def test_budget(self):
        b=RateBudget()
        self.assertTrue(all(b.allow(b"a",0) for _ in range(24)))
        self.assertFalse(b.allow(b"a",0))
        self.assertTrue(b.allow(b"a",61))
    def test_blocked_host(self):
        with TestClient(create_app(Path(self.tmp.name),httpx.MockTransport(self.provider),blocked={"project-A"}),base_url="https://testserver") as c:
            r=c.post("/live-api",headers={"Origin":"https://testserver","X-MiniCloud-Project-Token":A},json={"operation":"connect"})
            self.assertEqual(r.status_code,403)
    def test_security_headers(self):
        r=self.call("connect");self.assertEqual(r.headers["cache-control"],"no-store")
        self.assertIn("script-src 'self'",r.headers["content-security-policy"])
if __name__=="__main__":unittest.main()
