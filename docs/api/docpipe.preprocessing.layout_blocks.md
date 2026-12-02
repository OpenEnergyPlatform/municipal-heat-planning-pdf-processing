# docpipe.preprocessing.layout_blocks

`docpipe/preprocessing/layout_blocks.py`, read with `ast` by `scripts/build_docs.py`. The docstrings are the code's own: edit them there, not here.

layout_blocks.py: Turns the detections of one page into blocks.

Each surviving box becomes a text suppression, a saved table or image crop,
or a title or caption Block; classes outside those sets are ignored, since
the Stage 1 PyMuPDF text blocks already cover that content. The text in a
footnote box stays on the page, labelled `footnote` (owner decision
2026-11-17), and the document's log says how many text blocks and characters
that was.

Author: Felix Vossel

## Classes

### FootnoteTally

```python
@dataclass
class FootnoteTally
```

What the footnote class found on the pages of one document.

Fields:

- `blocks: int = 0`
- `chars: int = 0`

#### FootnoteTally.add

```python
def add(self, found: list[Block]) -> None
```

#### FootnoteTally.line

```python
def line(self) -> str
```

## Functions

### vertical_overlap_fraction

```python
def vertical_overlap_fraction(bbox_a: list[float], bbox_b: list[float]) -> float
```

Vertical overlap fraction, relative to the shorter of the two boxes.

### layer_reader

```python
def layer_reader(pg: PageData, fp) -> Callable[[list[float]], str]
```

What Stage 2 reads from the page's text layer inside a box (a title, a
caption, a table's source text). Nothing on a page whose layer Stage 1
found garbled (`PageData.text_garbled`): read here, its text would come
back as titles and captions after Stage 1 dropped it. Like a scan's, the
page's text comes from the model.

### process_page

```python
def process_page(
    pg: PageData,
    fp: fitz.Page,
    det_w: int,
    det_h: int,
    crop_image: Image.Image,
    detections: list[Detection],
    images_dir: Path,
    footnotes: Optional[FootnoteTally] = None,
) -> tuple[PageData, list[CropJob]]
```

Processes one page through all detection-type branches; returns the updated
PageData and the crop jobs still to be written.

*detections* are in detection-image pixel space (det_w x det_h), while
crops come from *crop_image*, which may be rendered at a different DPI.
*footnotes*, when given, is told which text blocks the footnote class
found on this page; they stay on it, labelled `footnote`.

[Back to the index](../README.md)
