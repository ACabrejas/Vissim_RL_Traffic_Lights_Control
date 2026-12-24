"""Convert one validated training variant to a downloadable offline recipe."""

import base64
import io
import re
import zipfile
from copy import deepcopy


def _recipe(config, target):
    try:
        from junctionrl.deployment import build_plan
    except ImportError as exc:
        raise ValueError("Offline recipes are unavailable in this installation. "
                         "Use a JunctionRL build with deployment support.") from exc
    return build_plan(deepcopy(config), target=target, workers=1)


def _bundle(files):
    """Accept only flat, unambiguous recipe names across Windows and Linux."""
    if not isinstance(files, dict) or not 1 <= len(files) <= 64:
        raise ValueError("Expected a nonempty deployment recipe.")
    seen = set()
    size = 0
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, content in files.items():
            if (not isinstance(name, str)
                    or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name)
                    or name.endswith(".") or name.casefold() in seen
                    or re.fullmatch(r"con|prn|aux|nul|com[0-9]|lpt[0-9]",
                                    name.split(".")[0], re.IGNORECASE)):
                raise ValueError("Invalid or ambiguous deployment filename.")
            seen.add(name.casefold())
            if not isinstance(content, str) or "\x00" in content:
                raise ValueError("Deployment files must be plain text.")
            payload = content.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
            size += len(payload)
            if size > 4 * 1024 * 1024:
                raise ValueError("Deployment recipe exceeds the 4 MiB preview limit.")
            item = zipfile.ZipInfo(name)
            item.create_system = 3
            item.external_attr = (0o100755 if name.endswith((".sh", ".sbatch")) else 0o100644) << 16
            archive.writestr(item, payload, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def export_plan(data, configs, yaml_texts):
    """The request handler has already validated the ordered study and its ID."""
    if set(data) != {"target", "variant", "definition"}:
        raise ValueError("Choose a variant and deployment target only.")
    target, variant = data["target"], data["variant"]
    if target not in ("batch", "slurm"):
        raise ValueError("Select Google Cloud Batch or Slurm.")
    if type(variant) is not int or not 1 <= variant <= len(configs):
        raise ValueError("Choose one available variant.")
    if len(yaml_texts) != len(configs):
        raise ValueError("Missing validated configuration.")
    config = configs[variant - 1]
    files = _recipe(config, target)
    payload = _bundle(files)
    label = "baseline" if variant == 1 else f"variant-{variant - 1}"
    return {
        "name": f"junctionrl-{target}-{label}.zip",
        "files": list(files),
        "archive": base64.b64encode(payload).decode("ascii"),
        "bytes": len(payload),
    }
