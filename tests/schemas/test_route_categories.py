import pytest
from pydantic import ValidationError

from tokenflash.schemas.model_routes import ModelRouteUpdateBase
from tokenflash.schemas.models import CategoryEnum


@pytest.mark.parametrize("category", [v.value for v in CategoryEnum])
def test_all_deployment_categories_round_trip_through_model_routes(category):
    route = ModelRouteUpdateBase(name="media", categories=[category])
    assert route.categories == [category]


def test_route_category_still_rejects_unknown_names():
    with pytest.raises(ValidationError):
        ModelRouteUpdateBase(name="media", categories=["not-an-engine"])
