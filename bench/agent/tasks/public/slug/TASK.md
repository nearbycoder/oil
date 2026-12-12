# Repair the queue name validator

The starter rejects some valid names and accepts malformed ones.
Fix `queue_name` without changing its signature. A name must be 1 to 16
bytes inclusive. It must begin with an ASCII lowercase letter and may
contain only lowercase ASCII letters, digits and single hyphens. A
hyphen cannot be last or touch another hyphen. For example, `jobs-2` is
valid and `jobs-` is invalid.
