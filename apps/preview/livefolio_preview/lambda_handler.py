"""API Gateway HTTP API v2 adapter; Lambda has no public function URL."""
from mangum import Mangum

from .api import app

handler = Mangum(app, lifespan="off", api_gateway_base_path="/dev")
