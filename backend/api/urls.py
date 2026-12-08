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
    path("health", HealthCheckView.as_view(), name="health-check-noslash"),
    path(
        "locations/autocomplete/",
        LocationAutocompleteView.as_view(),
        name="location-autocomplete",
    ),
    path(
        "locations/autocomplete",
        LocationAutocompleteView.as_view(),
        name="location-autocomplete-noslash",
    ),
    path("routes/", TruckRouteListView.as_view(), name="truck-routes"),
    path("routes", TruckRouteListView.as_view(), name="truck-routes-noslash"),
]
