"""JSON payloads of the auth routes (see Contrat d'API, section 03)."""

from common.roles import Role
from common.schemas import CamelModel


class LoginRequest(CamelModel):
    email: str
    password: str


class UserOut(CamelModel):
    id: str
    name: str
    email: str
    role: Role


class LoginResponse(CamelModel):
    access_token: str  # serialized as "accessToken"
    user: UserOut
