import pytest

import schemas
from tests._gateway_contract import load_gateway_schemas

gw = load_gateway_schemas()
pytestmark = pytest.mark.skipif(gw is None, reason="không có gateway-proxy/schemas.py")


@pytest.mark.parametrize("name", ["DetectedEntity", "InspectRequest", "InspectResponse"])
def test_fields_match_gateway(name):
    ours = getattr(schemas, name).model_fields
    theirs = getattr(gw, name).model_fields
    assert list(ours) == list(theirs)
    def norm(annotation) -> str:  # hai bản DetectedEntity nằm ở 2 module khác nhau
        return str(annotation).replace("gateway_schemas.", "").replace("schemas.", "")

    for field in ours:
        assert norm(ours[field].annotation) == norm(theirs[field].annotation), field
        assert ours[field].is_required() == theirs[field].is_required(), field
