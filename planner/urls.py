import json
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

from django.core.cache import cache
from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET
from django.views.generic import TemplateView

from .fuel import Gap
from .routing import RoutingError, plan
from .schema import schema


@csrf_exempt
def api(request):
    if request.method != "POST":
        return JsonResponse(
            {"error": "Use POST"}, status=405, headers={"Allow": "POST"}
        )
    if request.content_type != "application/json":
        return JsonResponse({"error": "Send application/json"}, status=415)
    try:
        payload = json.loads(request.body, parse_float=Decimal)
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object")
        if set(payload) - {"start", "finish", "mode", "departure_price_usd"}:
            raise ValueError(
                "Only start, finish, mode and departure_price_usd are supported"
            )
        result = plan(
            payload.get("start"),
            payload.get("finish"),
            payload.get("mode", "practical"),
            payload.get("departure_price_usd"),
        )
        result.update(start=payload["start"], finish=payload["finish"])
    except RequestDataTooBig:
        return JsonResponse({"error": "Payload too large"}, status=413)
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except Gap as exc:
        return JsonResponse({"error": str(exc)}, status=422)
    except RoutingError as exc:
        return JsonResponse({"error": str(exc)}, status=503)
    # Reuse the same map entry for an identical trip, even on repeated POSTs.
    key = (
        "link:"
        + sha256(
            json.dumps(
                [result[k] for k in ("start", "finish", "mode", "starting_fuel")]
            ).encode()
        ).hexdigest()
    )
    token = cache.get(key) or uuid4().hex
    cache.set(key, token, 1800)
    cache.set("map:" + token, result, 1800)
    return JsonResponse(
        {"map_url": request.build_absolute_uri("/map/" + token + "/"), **result}
    )


@require_GET
def page(request, token=None):
    result = (
        cache.get("map:" + token)
        if token and len(token) == 32 and token.isalnum()
        else None
    )
    if token and not result:
        return JsonResponse(
            {"error": "Map expired. Submit the route again."}, status=404
        )
    return render(request, "map.html", {"result": result})


urlpatterns = [
    path("", page),
    path("api/v1/route/", api),
    path("map/<str:token>/", page),
    path("docs/", TemplateView.as_view(template_name="docs.html")),
    path("openapi.json", schema),
]
