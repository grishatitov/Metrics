"""Use the published entropy functions without loading the authors' experiment drivers."""

import ast
from hashlib import md5
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile


archive = Path("/tmp/semantic-uncertainty.zip").read_bytes()
# Check against the archive checksum published by Zenodo.
if md5(archive, usedforsecurity=False).hexdigest() != "0bb96cb8200a72379e4265a261dc7a74":
    raise ValueError("Unexpected Semantic Uncertainty archive")

root = "jlko-semantic_uncertainty-b48e3c1"
source_path = f"{root}/semantic_uncertainty/uncertainty/uncertainty_measures/semantic_entropy.py"
with ZipFile(BytesIO(archive)) as release:
    source = ast.parse(release.read(source_path))
    license_text = release.read(f"{root}/LICENSE")

names = {"get_semantic_ids", "cluster_assignment_entropy"}
functions = [node for node in source.body if isinstance(node, ast.FunctionDef) and node.name in names]
if {function.name for function in functions} != names:
    raise ValueError("Missing functions in Semantic Uncertainty release")

output = Path("/opt/semantic-uncertainty")
output.mkdir(parents=True)
module = ast.Module(body=functions, type_ignores=[])
(output / "author_entropy.py").write_text("import numpy as np\n\n" + ast.unparse(module) + "\n", encoding="utf-8")
(output / "LICENSE.semantic_uncertainty").write_bytes(license_text)
