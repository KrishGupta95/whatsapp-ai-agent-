"""Tool/function schemas the model can call (spec §6). Provider-neutral JSON-schema dicts;
each provider translates them to its own SDK shape. Handlers live in app/crm/* and are
dispatched by the generate stage.

Phase 4 ships the two property tools; escalate_to_human (Phase 6) and book_meeting (Phase 7)
complete the set.
"""

SEARCH_PROPERTIES = {
    "name": "search_properties",
    "description": (
        "Find available properties matching the customer's criteria. ALWAYS call this to "
        "look up inventory — never recall properties from memory. Amounts are in Indian "
        "rupees (e.g. '1 crore' = 10000000, '50 lakh' = 5000000)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "city": {"type": "string", "description": "Location the customer names — a city, "
                     "area, locality, or landmark, e.g. 'Delhi', 'Dwarka', 'Yamuna Expressway'."},
            "budget_min": {"type": "number", "description": "Minimum price in rupees. Set ONLY "
                           "when the customer states a lower bound ('at least', 'above', "
                           "'starting from'). Leave empty for an approximate or upper budget."},
            "budget_max": {"type": "number", "description": "Maximum budget in rupees. For a "
                           "single or approximate figure ('around 1 crore', '1cr budget', "
                           "'under 80 lakh'), set this to that amount and leave budget_min empty."},
            "bedrooms": {"type": "integer", "description": "Required number of bedrooms (BHK)."},
            "property_type": {
                "type": "string",
                "description": "One of apartment/villa/plot/commercial. A 'flat' is an apartment.",
            },
        },
        "required": ["city"],
    },
}

GET_PROPERTY_MEDIA = {
    "name": "get_property_media",
    "description": (
        "Fetch more images or videos of a specific property. ALWAYS use this — never "
        "escalate — when the customer asks to see photos or videos ('send photos', 'more "
        "pics', 'koi aur photo', 'video dikhao'). Use the property id from a previous "
        "search_properties result or from RECENTLY SHOWN PROPERTIES in your instructions; if "
        "exactly one was shown, use it without asking."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "property_id": {"type": "string", "description": "The property's id from a search result."},
            "kind": {"type": "string", "description": "Optional filter: 'image' or 'video'."},
        },
        "required": ["property_id"],
    },
}

ESCALATE_TO_HUMAN = {
    "name": "escalate_to_human",
    "description": (
        "Hand the conversation to a human teammate. Call this when you cannot answer from the "
        "provided CONTEXT or tools (do not guess), or when the customer wants a discount / to "
        "negotiate, explicitly asks for a person, or is upset. Do NOT use this for a photo or "
        "video request, or a normal follow-up about a property already shown — use "
        "get_property_media for those."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "reason": {
                "type": "string",
                "description": "Short reason, e.g. 'discount', 'human request', 'cannot answer from documents'.",
            },
        },
        "required": ["reason"],
    },
}

BOOK_MEETING = {
    "name": "book_meeting",
    "description": (
        "Book a property visit / meeting once the customer has given a specific day and time. "
        "Resolve relative expressions (e.g. 'tomorrow evening', 'Saturday at 5') to an exact "
        "ISO 8601 date-time using the CURRENT DATE provided in your instructions. If the timing "
        "is vague or ambiguous, do NOT call this — first ask the customer to confirm a specific "
        "day and time."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "property_id": {
                "type": "string",
                "description": "Optional id of the property to visit, from a search result.",
            },
            "preferred_datetime": {
                "type": "string",
                "description": "The visit date-time in ISO 8601, e.g. '2026-07-07T18:00'.",
            },
            "notes": {"type": "string", "description": "Optional notes, e.g. a special request."},
        },
        "required": ["preferred_datetime"],
    },
}

TOOL_SCHEMAS = [SEARCH_PROPERTIES, GET_PROPERTY_MEDIA, BOOK_MEETING, ESCALATE_TO_HUMAN]
