"""Define what a route reads from its request before its own code runs."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status

from app.server.runs.run_registry import RunRegistry
from app.server.server_dependencies import ServerDependencies
from app.server.sign_in.authenticator import AuthenticationError
from app.settings import Settings


# Return the server dependencies that were opened when the server started
def read_server_dependencies(request: Request) -> ServerDependencies:
	return request.app.state.server_dependencies


# Return the run registry that holds the runs of the server
def read_run_registry(request: Request) -> RunRegistry:
	return request.app.state.run_registry


# Return the settings the server was created with
def read_settings(request: Request) -> Settings:
	return request.app.state.settings


# Return the access token a request carries in its Authorization header, or None
def read_access_token(request: Request) -> str | None:
	scheme, _, access_token = request.headers.get("authorization", "").partition(" ")
	return access_token if scheme.lower() == "bearer" and access_token else None


# Return the user a request acts for, refusing a request that must sign in and has not
async def read_owner_id(request: Request) -> UUID:
	authenticator = read_server_dependencies(request).authenticator
	try:
		authenticated_user = await authenticator.authenticate(read_access_token(request))
	except AuthenticationError as authentication_error:
		raise HTTPException(
			status.HTTP_401_UNAUTHORIZED,
			str(authentication_error),
			headers={"WWW-Authenticate": "Bearer"},
		) from authentication_error
	return authenticated_user.user_id


OwnerId = Annotated[UUID, Depends(read_owner_id)]
OpenServerDependencies = Annotated[ServerDependencies, Depends(read_server_dependencies)]
StartedRunRegistry = Annotated[RunRegistry, Depends(read_run_registry)]
LoadedSettings = Annotated[Settings, Depends(read_settings)]
