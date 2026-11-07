from pydantic import BaseModel


class MessageResponse(BaseModel):
    message: str


class HealthResponse(BaseModel):
    status: str
    database: str
    environment: str
    # False while MT5_CONNECTOR_MODE is "disabled": every add/reconnect
    # request would be rejected, so the app shows the pilot notice
    # instead of asking for broker credentials.
    mt5_connect_available: bool
