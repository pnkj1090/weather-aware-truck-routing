"""URL routing for the REST API application."""

from django.urls import path

from api.views import (
    HealthCheckView,
    LocationAutocompleteView,
    TruckRouteListView,
)

app_name = "api"

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="health-check"),
    path(
        "locations/autocomplete/",
        LocationAutocompleteView.as_view(),
        name="location-autocomplete",
    ),
    path("routes/", TruckRouteListView.as_view(), name="truck-routes"),
]
