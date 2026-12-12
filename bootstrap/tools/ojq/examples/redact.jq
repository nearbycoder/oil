# Keep the route and the tags, and redact the visitor before sharing a log.
def anonymize: .user.name = "[redacted]";
select(.path | startswith("/")) | anonymize | .tags |= map(ascii_downcase)
