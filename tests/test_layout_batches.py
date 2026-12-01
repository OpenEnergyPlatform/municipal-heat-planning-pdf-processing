"""Promise (owner decision 2026-11-08): Stage 2's main process only runs the
model and reads its pages. Its detections are those of the processor's
post-processing, the same scores, labels and boxes in the same order, AND
only of queries scoring at least the threshold. The model's inputs are built
ahead of the batch, on the model's device (owner decision 2026-12-01: on the
card), AND a batch whose inputs could not be built fails like a batch the
model could not run. Every crop of every page is written, by a thread, AND a
crop that cannot be written is not counted as written."""
import threading
from types import SimpleNamespace

import fitz
import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")             # Stage 2 runs where the model does
torch = pytest.importorskip("torch")

from docpipe.preprocessing import crops, layout, layout_blocks, layout_model  # noqa: E402
from docpipe.preprocessing.page_text import extract_all_pages                # noqa: E402


def outputs(batch=2, queries=30, classes=5, seed=0):
    g = torch.Generator().manual_seed(seed)
    return SimpleNamespace(
        logits=torch.randn(batch, queries, classes, generator=g) * 3,
        pred_boxes=torch.rand(batch, queries, 4, generator=g) * 0.5 + 0.1,
        order_logits=torch.randn(batch, queries, queries, generator=g),
        out_masks=torch.randn(batch, queries, 40, 40, generator=g))


def test_the_detections_are_the_processors_without_polygons():
    module = pytest.importorskip(
        "transformers.models.pp_doclayout_v3.image_processing_pp_doclayout_v3")
    processor = module.PPDocLayoutV3ImageProcessor()
    sizes = torch.tensor([[1754, 1240], [1240, 1754]])
    for seed in range(3):
        out = outputs(seed=seed)
        library = processor.post_process_object_detection(out, threshold=0.3,
                                                          target_sizes=sizes)
        ours = layout_model.kept_detections(out, sizes, 0.3)
        for lib, (scores, labels, boxes) in zip(library, ours):
            assert scores == lib["scores"].tolist()
            assert labels == lib["labels"].tolist()
            assert boxes == lib["boxes"].tolist()
            assert scores and all(s >= 0.3 for s in scores)


def test_a_threshold_above_every_score_keeps_nothing():
    out = outputs()
    kept = layout_model.kept_detections(out, torch.tensor([[100, 100]] * 2), 1.01)
    assert kept == [([], [], []), ([], [], [])]


def plan(tmp_path, pages=14):
    doc = fitz.open()
    for i in range(pages):
        doc.new_page().insert_text((72, 72), f"Seite {i + 1}")
    path = tmp_path / "plan.pdf"
    doc.save(path)
    return path


def run(tmp_path, monkeypatch, processor, process, device="cpu"):
    monkeypatch.setattr(layout_blocks, "process_page", process)
    monkeypatch.setattr(layout, "LAYOUT_RENDER_PROCS", 0)   # renders in this process
    pages, fitz_pages, doc, _ = extract_all_pages(plan(tmp_path))
    try:
        return layout.detect_layout_all_pages(
            pages, fitz_pages, tmp_path / "out", (processor, None, device))
    finally:
        doc.close()


def test_every_crop_is_written_and_an_unwritable_one_is_not(tmp_path, monkeypatch):
    built, devices = [], set()

    def processor(images, return_tensors, device):
        built.append(len(images))
        devices.add(device)
        return {"pixel_values": torch.zeros(len(images), 1)}

    def infer(images, processor, model, device, inputs=None):
        assert inputs is not None and len(inputs["pixel_values"]) == len(images)
        return [[] for _ in images]

    jobs = {}

    def process(pg, fp, width, height, crop_img, dets, images_dir, footnotes):
        images_dir.mkdir(parents=True, exist_ok=True)
        rgb = np.full((8 + pg.page_number, 9, 3), pg.page_number, dtype=np.uint8)
        # the failure by construction: page 7's crop goes to a missing folder
        where = images_dir / ("missing" if pg.page_number == 7 else "")
        job = crops.CropJob(f"p{pg.page_number}", where / f"p{pg.page_number}.png", rgb)
        jobs[pg.page_number] = job
        return pg, [job]

    monkeypatch.setattr(layout_model, "infer_batch", infer)
    written, threads = {}, set()
    real_write = crops.write_crop

    def write(job):
        threads.add(threading.current_thread().name.split("_")[0])
        written[job.block_id] = real_write(job)
        return written[job.block_id]

    monkeypatch.setattr(crops, "write_crop", write)
    # A device of the model's, whatever it is called: the inputs are built
    # there, not on the CPU (the processor took no device before).
    run(tmp_path, monkeypatch, processor, process, device="cuda:7")
    assert built == [12, 2]
    assert devices == {"cuda:7"}
    assert written == {f"p{n}": n != 7 for n in range(1, 15)}
    assert threads == {"stage2-crops"}
    for n, job in jobs.items():
        if n == 7:
            assert not job.out_path.exists()
        else:
            assert job.out_path.read_bytes() == crops.encode_crop(job)[2]


def test_a_batch_whose_inputs_could_not_be_built_fails(tmp_path, monkeypatch):
    def processor(images, return_tensors, device):
        raise RuntimeError("no inputs")

    def model(**inputs):
        raise AssertionError("the model must not run without its inputs")

    monkeypatch.setattr(layout_blocks, "process_page",
                        lambda pg, *a: (pg, []))
    monkeypatch.setattr(layout, "LAYOUT_RENDER_PROCS", 0)   # renders in this process
    pages, fitz_pages, doc, _ = extract_all_pages(plan(tmp_path))
    try:
        with pytest.raises(layout.LayoutDetectionFailed):
            layout.detect_layout_all_pages(
                pages, fitz_pages, tmp_path / "out", (processor, model, "cpu"))
    finally:
        doc.close()


def test_the_inputs_are_built_on_the_models_device_where_built_late():
    """A batch whose inputs were not built ahead builds them in `infer_batch`
    on the model's device too."""
    devices = []

    def processor(images, return_tensors, device):
        devices.append(device)
        return {"pixel_values": torch.zeros(len(images), 3, 4, 4)}

    def model(**inputs):
        raise RuntimeError("stop after the inputs")
    with pytest.raises(RuntimeError, match="stop after the inputs"):
        layout_model.infer_batch([object(), object()], processor, model, "cpu")
    assert devices == ["cpu"]


def test_the_processor_of_the_model_takes_a_device():
    """The processor PP-DocLayoutV3 loads is the fast one, which resizes and
    normalizes on the device it is given; on the CPU it gives what it gave
    without one."""
    from PIL import Image
    module = pytest.importorskip(
        "transformers.models.pp_doclayout_v3.image_processing_pp_doclayout_v3_fast")
    processor = module.PPDocLayoutV3ImageProcessorFast()
    images = [Image.new("RGB", (124, 175), (200, 180, 160)),
              Image.new("RGB", (175, 124), (10, 20, 30))]
    there = layout_model.model_inputs(processor, images, "cpu")
    plain = processor(images=images, return_tensors="pt")
    assert there["pixel_values"].device.type == "cpu"
    assert all(torch.equal(there[k], plain[k]) for k in plain)
