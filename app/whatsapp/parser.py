_MEDIA_TYPES = ("audio", "image", "document")  # types we download + understand (spec §8)


def parse_inbound(payload: dict) -> list[dict]:
    """Extract inbound messages from a WhatsApp webhook payload.

    Text -> {..., type: "text", text}. Audio/image/document -> {..., type, media_id, mime_type};
    the media stage downloads and turns these into text. Other types are ignored.
    """
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            phone_number_id = value.get("metadata", {}).get("phone_number_id")
            for msg in value.get("messages", []):
                mtype = msg.get("type")
                base = {"phone_number_id": phone_number_id, "from": msg["from"],
                        "id": msg["id"], "type": mtype}
                if mtype == "text":
                    out.append({**base, "text": msg["text"]["body"]})
                elif mtype in _MEDIA_TYPES:
                    media = msg.get(mtype, {})
                    out.append({**base, "media_id": media.get("id"),
                                "mime_type": media.get("mime_type")})
    return out
