"""Fixed-operation Railway API client. Never accepts arbitrary GraphQL or URLs."""
import re
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

ENDPOINT = "https://backboard.railway.com/graphql/v2"
ID = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$"
REPO = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$"
NAME = r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,63}$"

QUERIES = {
    "scope": "query { projectToken { projectId environmentId } }",
    "project": """query Project($id: String!) { project(id: $id) { id name services { edges { node { id name } } } environments { edges { node { id name } } } } }""",
    "create": """mutation Create($input: ServiceCreateInput!) { serviceCreate(input: $input) { id name } }""",
    "deployments": """query Deployments($input: DeploymentListInput!) { deployments(input: $input, first: 15) { edges { node { id status createdAt } } } }""",
    "instance": """query Instance($serviceId: String!, $environmentId: String!) { serviceInstance(serviceId: $serviceId, environmentId: $environmentId) { serviceName latestDeployment { id status createdAt } } }""",
    "logs": """query Logs($deploymentId: String!, $limit: Int) { deploymentLogs(deploymentId: $deploymentId, limit: $limit) { timestamp message severity } }""",
    "build_logs": """query BuildLogs($deploymentId: String!, $limit: Int) { buildLogs(deploymentId: $deploymentId, limit: $limit) { timestamp message severity } }""",
    "domains": """query Domains($projectId: String!, $environmentId: String!, $serviceId: String!) { domains(projectId: $projectId, environmentId: $environmentId, serviceId: $serviceId) { serviceDomains { id domain targetPort } } }""",
    "domain": """mutation Domain($input: ServiceDomainCreateInput!) { serviceDomainCreate(input: $input) { id domain } }""",
    "redeploy": """mutation Redeploy($serviceId: String!, $environmentId: String!) { serviceInstanceRedeploy(serviceId: $serviceId, environmentId: $environmentId) }""",
    "rollback": """mutation Rollback($id: String!) { deploymentRollback(id: $id) { id } }""",
}
FIELDS = {"scope":"projectToken","project":"project","create":"serviceCreate","deployments":"deployments","instance":"serviceInstance","logs":"deploymentLogs","build_logs":"buildLogs","domains":"domains","domain":"serviceDomainCreate","redeploy":"serviceInstanceRedeploy","rollback":"deploymentRollback"}

class GatewayError(Exception):
    def __init__(self, message: str, status: int=400):
        super().__init__(message)
        self.status = status

class RailClient:
    def __init__(self, token: str, client: httpx.AsyncClient):
        self.token = token
        self.client = client

    async def call(self, operation: str, variables: dict | None = None):
        # Fixed provider URL; no redirects or retries (mutations may have committed).
        try:
            async with self.client.stream("POST", ENDPOINT, headers={
                "Project-Access-Token": self.token,
                "Content-Type": "application/json", "Accept": "application/json",
            }, json={"query": QUERIES[operation], "variables": variables or {}}) as response:
                if response.status_code in (401,403):
                    raise GatewayError("Railway denied access. Check the project token, GitHub connection and project permissions.", 403)
                if response.status_code == 429:
                    raise GatewayError("Railway rate limit reached. Wait before retrying.", 429)
                if response.status_code >= 500:
                    raise GatewayError("Railway is temporarily unavailable. Check its dashboard before retrying a write.", 502)
                if response.status_code >= 300 and response.status_code < 400:
                    raise GatewayError("Unexpected redirect from Railway.", 502)
                chunks=[]; size=0
                async for chunk in response.aiter_bytes():
                    size+=len(chunk)
                    if size>1_048_576:
                        raise GatewayError("Railway response exceeded the size limit.", 502)
                    chunks.append(chunk)
            import json
            payload=json.loads(b"".join(chunks))
        except (httpx.HTTPError, ValueError):
            raise GatewayError("Could not reach Railway or read its response. Check the Railway dashboard before retrying.",502) from None
        if not isinstance(payload,dict):
            raise GatewayError("Unexpected Railway response.",502)
        if payload.get("errors"):
            # Avoid returning provider error details that could contain credential material.
            codes={str(x.get("extensions",{}).get("code","")) for x in payload["errors"] if isinstance(x,dict)}
            if codes & {"UNAUTHENTICATED","FORBIDDEN","UNAUTHORIZED"}:
                raise GatewayError("Railway rejected this token or operation. Check project permissions.",403)
            raise GatewayError("Railway rejected this request. Check GitHub access, project limits, and the Railway dashboard for details.",400)
        data=payload.get("data")
        if not isinstance(data,dict) or FIELDS[operation] not in data:
            raise GatewayError("Railway did not return the expected result.",502)
        return data[FIELDS[operation]]

@dataclass(frozen=True)
class Scope:
    project_id: str
    environment_id: str

class Input(BaseModel):
    model_config=ConfigDict(extra="forbid")
    operation: str = Field(max_length=24)
    service_id: str | None = Field(default=None, pattern=ID)
    deployment_id: str | None = Field(default=None, pattern=ID)
    name: str | None = Field(default=None, pattern=NAME)
    repo: str | None = Field(default=None, pattern=REPO)
    port: int | None = Field(default=None, ge=1, le=65535)
    confirmed: bool = False

def nodes(connection):
    return [edge["node"] for edge in connection.get("edges",[]) if edge and isinstance(edge.get("node"),dict)] if isinstance(connection,dict) else []

async def get_scope(client, blocked=frozenset()):
    result=await client.call("scope")
    if not isinstance(result,dict) or not all(isinstance(result.get(f),str) and re.fullmatch(ID,result[f]) for f in ("projectId","environmentId")):
        raise GatewayError("Use an environment-scoped Railway project token, not an account or workspace token.",403)
    if result["projectId"] in blocked:
        raise GatewayError("This project belongs to the MiniCloud host. Create a separate project in your own account.",403)
    return Scope(result["projectId"],result["environmentId"])

async def get_project(client, scope):
    project=await client.call("project", {"id":scope.project_id})
    if not isinstance(project,dict) or project.get("id")!=scope.project_id:
        raise GatewayError("Project not accessible with this token.",403)
    environments=nodes(project.get("environments"))
    if not any(e.get("id")==scope.environment_id for e in environments):
        raise GatewayError("Project token environment is not available.",403)
    return project,environments,nodes(project.get("services"))

async def deployments(client,scope,service_id):
    data=await client.call("deployments",{"input":{"projectId":scope.project_id,"environmentId":scope.environment_id,"serviceId":service_id}})
    return nodes(data)

def require_confirmation(body):
    if not body.confirmed:
        raise GatewayError("Confirm that the change uses your Railway account and may consume your credits.")

async def dispatch(client,body:Input,blocked=frozenset()):
    op=body.operation
    if op not in {"connect","create","detail","logs","build_logs","domain","redeploy","rollback"}:
        raise GatewayError("Unsupported operation.")
    scope=await get_scope(client,blocked)
    project,environments,services=await get_project(client,scope)
    if op=="connect":
        return {"project":{"id":scope.project_id,"name":project["name"]},"environment":{"id":scope.environment_id,"name":next(e["name"] for e in environments if e["id"]==scope.environment_id)},"services":services}
    if op=="create":
        require_confirmation(body)
        # Service creation may be project-wide. Only allow a dedicated single-environment project.
        if len(environments)!=1:
            raise GatewayError("Use a separate project with one environment for new services.")
        if not body.name or not body.repo:
            raise GatewayError("Service name and GitHub owner/repository are required.")
        if any(x.get("name","").casefold()==body.name.casefold() for x in services):
            raise GatewayError("A service with this name already exists. Select it instead.",409)
        if len(services)>=5:
            raise GatewayError("MiniCloud limits this project to five services. Manage other services directly on Railway.",409)
        return {"service":await client.call("create",{"input":{"projectId":scope.project_id,"name":body.name,"source":{"repo":body.repo}}})}
    service=next((s for s in services if s.get("id")==body.service_id),None)
    if service is None:
        raise GatewayError("Service not found in the token's project.",404)
    identifiers={"serviceId":service["id"],"environmentId":scope.environment_id}
    # Ensure the service exists in the scoped environment before any operation.
    instance=await client.call("instance",identifiers)
    if not isinstance(instance,dict):
        raise GatewayError("Service is not available in the token's environment.",404)
    if op=="detail":
        ds=await deployments(client,scope,service["id"])
        domain_data=await client.call("domains",{"projectId":scope.project_id,**identifiers})
        return {"service":service,"instance":instance,"deployments":ds,"domains":domain_data.get("serviceDomains",[]) if isinstance(domain_data,dict) else []}
    if op=="domain":
        require_confirmation(body)
        data=await client.call("domains",{"projectId":scope.project_id,**identifiers})
        existing=data.get("serviceDomains",[]) if isinstance(data,dict) else []
        if existing:
            return {"domain":existing[0],"existing":True}
        return {"domain":await client.call("domain",{"input":{**identifiers,**({"targetPort":body.port} if body.port else {})}})}
    if op=="redeploy":
        require_confirmation(body)
        latest=instance.get("latestDeployment") or {}
        if latest.get("status") in {"INITIALIZING","QUEUED","BUILDING","DEPLOYING","WAITING"}:
            raise GatewayError("Wait for the current deployment to finish.",409)
        return {"result":await client.call("redeploy",identifiers)}
    ds=await deployments(client,scope,service["id"])
    release=next((d for d in ds if d.get("id")==body.deployment_id),None)
    if release is None:
        raise GatewayError("Deployment not found in this service or environment.",404)
    if op in {"logs","build_logs"}:
        rows=await client.call(op,{"deploymentId":release["id"],"limit":100})
        # Limit individual messages and total returned log size; no server persistence.
        return {"logs":[{"timestamp":str(x.get("timestamp",""))[:40],"severity":str(x.get("severity",""))[:16],"message":str(x.get("message",""))[:2000].replace(client.token,"[redacted]")} for x in (rows or [])[-100:] if isinstance(x,dict)]}
    require_confirmation(body)
    if release.get("status") not in {"SUCCESS","REMOVED"}:
        raise GatewayError("Select a previously successful deployment; Railway checks retention and rollback eligibility.")
    if release["id"]==(instance.get("latestDeployment") or {}).get("id"):
        raise GatewayError("Select an earlier release.")
    return {"result":await client.call("rollback",{"id":release["id"]})}
