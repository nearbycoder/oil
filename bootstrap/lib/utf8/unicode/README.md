# Unicode data in Oil

These compact Oil sources and conformance fixtures derive from the
[Unicode 18.0.0 Character Database](https://www.unicode.org/Public/18.0.0/ucd/).
The [Unicode License v3](LICENSE.txt) accompanies the data. The generated
functions are balanced decision trees over property transitions with
special handling for alternating case pairs and Hangul syllables. The
classifier, technical predicates, category, script, extension and grapheme
tables share a compact format. A leaf stores up to four successive values
within a page of 256 code points. ASCII has a shorter decision tree. Programs
need no external data files, libraries or generator at build or run time.

## Behavior

* [Default extended grapheme clusters](https://www.unicode.org/reports/tr29/tr29-49.html)
  use Grapheme_Cluster_Break, Indic_Conjunct_Break and Extended_Pictographic.
  [grapheme.hex](grapheme.hex) preserves the 853 cases of the
  [official test data](https://www.unicode.org/Public/18.0.0/ucd/auxiliary/GraphemeBreakTest.txt)
  in source order. Each line contains one input. Each space-delimited
  field encodes a complete expected cluster as hexadecimal UTF-8 bytes.
* [Case folding](https://www.unicode.org/Public/18.0.0/ucd/CaseFolding.txt)
  uses C and S mappings for the simple fold, C and F for the full fold.
  Unmapped scalars keep their value. Full folds may expand one scalar to
  two or three. The library omits the T mappings for Turkic tailoring.
* Letter, mark and decimal are general categories L, M and Nd. Greek means
  Script=Greek. Uppercase, Lowercase and Alphabetic are the derived binary
  properties. White_Space comes from PropList.
* The [Unicode regex word class](https://www.unicode.org/reports/tr18/#Compatibility_Properties)
  combines Alphabetic, all marks, decimal digits, connector punctuation
  and Join_Control. Word boundaries test transitions of that predicate.
* [Property names](https://www.unicode.org/Public/18.0.0/ucd/PropertyAliases.txt)
  and [value aliases](https://www.unicode.org/Public/18.0.0/ucd/PropertyValueAliases.txt)
  select 30 categories, eight category groups, 179 script tags and the
  13 binary properties listed in the [query API](../README.md#named-property-search).
  A 16-bit hash chooses a candidate, then the normalized bytes must match.
* [Script extensions](https://www.unicode.org/Public/18.0.0/ucd/ScriptExtensions.txt)
  replace the primary script on 741 code points in this version. The
  generator deduplicates those assignments into 120 sets. Other code
  points use the primary script, including Unknown when unassigned.

## Reproduction

The [generator](generate.py) uses only the Python 3.9+ standard library.
It reads a local copy of the following files relative to the UCD root,
checking the pinned SHA-256 of every input it consumes.

```text
CaseFolding.txt
DerivedCoreProperties.txt
PropList.txt
PropertyAliases.txt
PropertyValueAliases.txt
ScriptExtensions.txt
Scripts.txt
auxiliary/GraphemeBreakProperty.txt
auxiliary/GraphemeBreakTest.txt
emoji/emoji-data.txt
extracted/DerivedGeneralCategory.txt
```

Run from this directory with a populated local data directory.

```sh
python3 generate.py /path/to/18.0.0/ucd
git diff --exit-code -- .
../verify.sh
```

The generator hashes the expected classifications and mappings directly
from the input data before compressing it. Verification executes the Oil
sources over the entire U+0000 through U+10FFFF range, including surrogate
slots, and compares digests. The grapheme tests separately check all byte
offsets of every official input. When updating versions, review the
segmentation rules, expansion bounds, source hashes and expected test
count as well as the generated files.
