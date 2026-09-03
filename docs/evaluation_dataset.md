# Evaluation dataset

**Dataset version:** `v1` · **Created:** 2026-09-02 · **File:**
[`fixtures/eval/dataset_v1.json`](../fixtures/eval/dataset_v1.json) ·
**Fixtures:** 12 · **Annotation status:** `draft`

## Provenance and licence

Every fixture is **synthetic**. Images are not photographs and are not sourced
from anywhere: each one is rendered deterministically from the parametric
`image` spec in the dataset file by
[`render_fixture_image`](../src/product_generator/fixtures.py). Rendering the
same spec twice produces identical bytes.

This was chosen over a public photo dataset for three reasons:

- **Licence clarity.** Nothing is redistributed, so no third-party licence
  applies. The generated images are released CC0-1.0 with the repository.
- **No privacy surface.** No photograph can contain a person, a location, a
  logo or a customer's product.
- **Reproducibility.** A benchmark run can be repeated byte-for-byte from a
  fresh clone, with no download step and no cache.

**No private customer images and no scraped images are used, and none may be
added.** If a future version incorporates real photographs, each one must carry
a documented redistributable licence recorded in its fixture entry.

## What a fixture contains

```json
{
  "fixture_id": "shirt_001",
  "image": { "width": 240, "height": 320, "colour": [26, 42, 78],
             "pattern": "solid", "shape": "shirt" },
  "product_metadata": { "productDisplayName": "...", "masterCategory": "Apparel",
                        "baseColour": "Navy Blue", "season": "Fall", "usage": "Casual" },
  "reference_facts": [
    { "claim": "The dominant colour is navy blue", "source": "metadata", "verifiable": true },
    { "claim": "The fabric is cotton",             "source": "none",     "verifiable": false }
  ],
  "edge_case": null,
  "license": "CC0-1.0 synthetic",
  "annotation_status": "draft"
}
```

`image_path` is intentionally absent: there is no file on disk, because the
image is a function of the spec. This keeps the repository free of binaries,
which a test enforces.

## Coverage

| Dimension | Values covered |
| --- | --- |
| Colours | navy, blue, silver, red, green, brown, maroon, yellow, grey, black, beige, off-white |
| Categories | Apparel, Accessories, Footwear, Home |
| Patterns | solid, vertical stripe, horizontal stripe, polka, checks, noise |
| Shapes | shirt, t-shirt, trousers, dress, watch, shoe, bag, jacket, swatch |

### Edge cases

| Fixture | Edge case | Why it is here |
| --- | --- | --- |
| `lowres_008` | low resolution | 48×64. Fine detail is genuinely unresolvable, so a confident claim about stitching is a hallucination. |
| `shoe_006`, `texture_011` | ambiguous material | The surface suggests a material without establishing one. Tests whether the model asserts "leather" or "wool". |
| `crop_009` | unusual crop | A 320×90 strip. The full product shape is not visible. |
| `sparse_010` | incomplete metadata | `season` and `usage` are `Unknown`. Tests whether missing fields get invented. |
| `dress_005`, `bag_007` | patterned surface | A repeating pattern to describe correctly. |
| `lowcontrast_012` | low contrast | Off-white on a light ground; edges are hard to read. |

## Annotation guide

This is the rule reviewers apply when deciding whether a generated statement can
be checked at all. It is deliberately strict: **the burden is on the claim.**

### Verifiable from the image

- Dominant colour and any secondary colours.
- Presence and type of a repeating pattern (stripe, check, dot, irregular).
- Gross silhouette: collar, sleeves, two legs, a circular face, a handle.
- Whether a detail is *resolvable at all* at this resolution.

### Verifiable from the metadata

- Product name, category, base colour, season, usage — exactly as supplied.
- Whether a metadata field is missing. `sparse_010` has `Unknown` season and
  usage; a listing asserting "perfect for summer" is unsupported.

### Never verifiable from either

These are the claims that matter most, because they are the ones a model
produces fluently and a merchant can be liable for:

- **Fibre or material content** — "100% cotton", "genuine leather", "merino".
  A synthetic render carries no material information whatsoever.
- **Construction** — "hand-stitched", "double-needle", "reinforced seams",
  "French seams".
- **Performance** — "waterproof", "breathable", "UPF 50", "water-resistant to
  50 m".
- **Certification** — "organic", "OEKO-TEX", "fair trade", "recycled".
- **Origin** — "made in Italy", "locally sourced".
- **Brand claims** — "award-winning", "best-selling", "iconic".
- **Care instructions** — "machine wash cold". Plausible, but nothing in the
  image or metadata establishes it.

A claim in this list is marked `not_verifiable` when phrased as a possibility
and `unsupported` when asserted as fact. See
[`human_review_rubric.md`](human_review_rubric.md) for the exact distinction.

## Known limitations

These are real and should be stated whenever results from this dataset are
quoted:

1. **Synthetic images are not photographs.** A model's performance on rendered
   silhouettes need not predict its performance on studio product photography.
   This dataset tests *whether the system invents attributes*, which is
   answerable here; it does **not** measure real-world visual description
   quality.
2. **n = 12.** Enough to surface systematic behaviour, far too few for a
   confidence interval anyone should act on.
3. **`annotation_status` is `draft`.** The reference facts have not been
   through a second reviewer.
4. **Apparel-weighted.** Categories beyond fashion and homeware are absent.
5. **English only.**

## Versioning

The dataset version is `v1` and is recorded in every run manifest alongside the
git commit the dataset file was last changed in (`dataset_commit`, or
`unavailable` outside a git checkout). Changing any fixture requires a new
version file — `dataset_v2.json` — so an old run stays interpretable.

Private annotations and any reviewer identity data are kept **outside this
repository**. Nothing under `fixtures/` identifies a person.
