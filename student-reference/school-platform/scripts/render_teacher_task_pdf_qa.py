from __future__ import annotations

from pathlib import Path

from app.services.ailearning import teacher_tasks


def main() -> None:
    image = (
        "data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 "
        "width=%22120%22 height=%2260%22%3E%3Crect width=%22120%22 height=%2260%22 "
        "fill=%22%23dbeafe%22/%3E%3Ctext x=%2260%22 y=%2235%22 text-anchor=%22middle%22 "
        "font-size=%2216%22%3E120x60%3C/text%3E%3C/svg%3E"
    )

    def payload(_qid: str, _paper_id: str = "") -> dict:
        return {
            "stem": (
                f'<p>函数图像如下：</p><img src="{image}" style="width:240px;height:auto">'
                '<p>求 $f(x)=x^2$ 的最小值。</p>'
            ),
            "options": ["A. 0", "B. 1", "C. 2", "D. 3"],
            "question_type": "单选题",
        }

    teacher_tasks._question_payload = payload
    html = teacher_tasks._build_student_print_html(
        title="AI组卷 PDF 回归样例",
        student_name="测试学生",
        class_name="测试班",
        subject_name="数学",
        questions=[{"qid": "qa-1", "qtype": "单选题"}],
    )
    output_dir = Path(__file__).resolve().parents[1] / "output" / "pdf"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "ai-task-pdf-regression-sample.pdf"
    print("rendering synthetic PDF with headless Chrome...", flush=True)
    rendered = teacher_tasks._html_documents_to_pdfs([html] * 6)
    output_path.write_bytes(rendered[0])
    print(f"rendered {len(rendered)} PDFs with a maximum concurrency of {teacher_tasks.MAX_PDF_RENDER_WORKERS}", flush=True)
    print(output_path, flush=True)


if __name__ == "__main__":
    main()
