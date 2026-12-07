"""Local document admission only; never import detector or model clients."""
import json
import hashlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paper_compiler.document_admission import DocumentAdmissionError, VERSION
from paper_compiler.frontend import build_paper


def check_document(pdf):
    """Only a built, contract-validated Paper earns a complete or partial proof."""
    digest = hashlib.sha256(Path(pdf).read_bytes()).hexdigest()
    try:
        # Admission is deliberately able to compile a partial IR: callers can
        # then run independent rules and mark bibliography-dependent ones as
        # unavailable instead of skipping the entire review.
        ir = build_paper(Path(pdf), include_citations=False, allow_incomplete_structure=True, thesis_only=True)
        return {**ir['metadata']['document_admission'], 'sha256': digest, 'compiled': True}
    except DocumentAdmissionError as error:
        return {**error.assessment, 'sha256': digest, 'compiled': False}
    except Exception:
        return {'version': VERSION, 'status': 'rejected', 'stage': 'compilation',
                'reason_code': 'paper_model_compile_failed', 'sha256': digest, 'compiled': False,
                'reason': 'PDF 无法完成 Paper Model 构建和结构校验；本次未执行任何论文规则。'}

if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(2)
    import pymupdf

    # Recovered PDF syntax diagnostics can be printed on stdout before the proof.
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    print(json.dumps(check_document(sys.argv[1]), ensure_ascii=True))
