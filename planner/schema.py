"""OpenAPI contract for the public JSON endpoint."""

from django.http import JsonResponse


def obj(**fields):
    return {
        "type": "object",
        "required": list(fields),
        "properties": fields,
        "additionalProperties": False,
    }


def array(item, minimum=1):
    return {"type": "array", "items": item, "minItems": minimum}


def content(schema):
    return {"application/json": {"schema": schema}}


string = {"type": "string"}
boolean = {"type": "boolean"}
number = {"type": "number", "minimum": 0}
point = {
    **array({"type": "number"}, 2),
    "maxItems": 2,
    "description": "Longitude, latitude",
}
mode = {
    **string,
    "enum": ["practical", "cheapest"],
    "default": "practical",
    "description": "Practical may spend up to $2 extra per trip to skip purchases under 5 gallons.",
}
city = {
    **string,
    "maxLength": 120,
    "description": "US postal city and two-letter state or DC",
}
request_schema = obj(
    start=city,
    finish=city,
    mode=mode,
    departure_price_usd={
        "description": "Optional starting fuel price in USD per gallon. Overrides the local departure offer.",
        "oneOf": [
            {
                "type": "number",
                "minimum": 0,
                "exclusiveMinimum": True,
                "maximum": 1000,
                "exclusiveMaximum": True,
            },
            {"type": "string", "pattern": r"^[0-9]{1,3}(\.[0-9]{1,8})?$"},
        ],
    },
)
request_schema.update(
    required=["start", "finish"],
    example={"start": "Oklahoma City, OK", "finish": "Chicago, IL"},
)
stop = obj(
    id=string,
    name=string,
    address=string,
    city=string,
    point=point,
    price=string,
    precision=string,
    offset_miles=number,
    mile=number,
    gallons=number,
    cost_usd=string,
    next_leg_miles=number,
    range_after_miles={**number, "maximum": 500},
    arrival_range_miles=number,
)
trip = obj(
    start=string,
    finish=string,
    distance_miles=number,
    gallons=number,
    mode=mode,
    minimum_cost_usd=string,
    total_cost_usd=string,
    premium_usd=string,
    starting_fuel={
        **obj(
            price=string,
            price_source=string,
            mile=number,
            gallons=number,
            cost_usd=string,
            next_leg_miles=number,
            range_after_miles={**number, "maximum": 500},
            arrival_range_miles=number,
        ),
        "nullable": True,
        "description": "Priced pre-trip fuel included in total. Null when filling at a listed departure station.",
    },
    fuel_stops=array({"$ref": "#/components/schemas/Purchase"}, 0),
    geometry=obj(type={**string, "enum": ["LineString"]}, coordinates=array(point, 2)),
    routing_cache_hit=boolean,
    plan_cache_hit=boolean,
    sample_data={**boolean, "description": "True for the bundled fictional demo CSV."},
    assumptions=string,
    map_url={**string, "format": "uri"},
)
errors = {
    "400": "Invalid input or disconnected route",
    "405": "POST required",
    "413": "Body exceeds 4096 bytes",
    "415": "JSON required",
    "422": "Insufficient fuel coverage",
    "503": "Catalog or routing service unavailable",
}


def schema(request):
    responses = {
        code: {"description": message, "content": content(obj(error=string))}
        for code, message in errors.items()
    }
    responses["200"] = {
        "description": "Fixed route estimate with an expiring interactive map",
        "content": content({"$ref": "#/components/schemas/Trip"}),
    }
    operation = {
        "summary": "Plan US fuel purchases",
        "operationId": "planRoute",
        "requestBody": {"required": True, "content": content(request_schema)},
        "responses": responses,
    }
    return JsonResponse(
        {
            "openapi": "3.0.3",
            "info": {
                "title": "Milewise",
                "version": "1.0.0",
                "description": "10 MPG, 500 miles maximum. Without a local offer, starting fuel uses the state or national CSV median unless supplied. Excludes detours.",
            },
            "components": {"schemas": {"Trip": trip, "Purchase": stop}},
            "paths": {"/api/v1/route/": {"post": operation}},
        }
    )
