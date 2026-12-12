# Prevent partial writes

The starter can leave half a two-byte header in the output when it
returns an error. Repair `stamp` for every valid slice. Write `kind` and
`flags` into bytes 0 and 1 respectively and return `ok(2)`. For a slice
shorter than two bytes return `err(10)`. Otherwise if kind exceeds 255
return `err(11)`, then if flags exceeds 255 return `err(12)`. These checks
take priority in the order given. Errors must leave the whole buffer
unchanged. Preserve every other byte on success.

The caller takes length, kind and flags as decimal arguments. For example,
length 2, kind 3 and flags 256 must leave the original bytes intact.
