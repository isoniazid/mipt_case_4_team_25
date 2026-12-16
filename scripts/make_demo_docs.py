"""Генерирует небольшой демонстрационный корпус .docx (data/demo) без сторонних библиотек.

Запуск из корня репозитория:  python scripts/make_demo_docs.py
Документы вымышленные: нужны, чтобы проверить сервис до получения Dataset A.
"""
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""
RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""
STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:style w:type="paragraph" w:styleId="1"><w:name w:val="heading 1"/></w:style>
<w:style w:type="paragraph" w:styleId="2"><w:name w:val="heading 2"/></w:style>
</w:styles>"""
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def para(text, style=None):
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{ppr}<w:r><w:t xml:space=\"preserve\">{escape(text)}</w:t></w:r></w:p>"


def table(rows):
    out = "<w:tbl>"
    for row in rows:
        out += "<w:tr>" + "".join(f"<w:tc>{para(c)}</w:tc>" for c in row) + "</w:tr>"
    return out + "</w:tbl>"


def write_docx(path, blocks):
    body = ""
    for b in blocks:
        if isinstance(b, tuple) and b[0] == "h1":
            body += para(b[1], "1")
        elif isinstance(b, tuple) and b[0] == "h2":
            body += para(b[1], "2")
        elif isinstance(b, list):
            body += table(b)
        else:
            body += para(b)
    doc = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W}><w:body>{body}</w:body></w:document>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/_rels/document.xml.rels", DOC_RELS)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", STYLES)


DOCS = {
    "DEMO-HR-001": [
        ("h1", "Регламент предоставления ежегодных отпусков"),
        ("h2", "1. Общие положения"),
        "Настоящий регламент устанавливает порядок планирования и предоставления ежегодных оплачиваемых отпусков работникам ООО «Пример».",
        "Ежегодный основной оплачиваемый отпуск предоставляется продолжительностью 28 календарных дней.",
        ("h2", "2. График отпусков"),
        "График отпусков утверждается директором не позднее 15 декабря текущего года на следующий календарный год.",
        "Работник подаёт заявление на отпуск в отдел кадров не позднее чем за 14 календарных дней до его начала.",
        "Отпуск может быть разделён на части, при этом хотя бы одна из частей должна быть не менее 14 календарных дней.",
        ("h2", "3. Оплата отпуска"),
        "Отпускные выплачиваются не позднее чем за 3 календарных дня до начала отпуска.",
    ],
    "DEMO-IT-002": [
        ("h1", "Инструкция по информационной безопасности для сотрудников"),
        ("h2", "1. Пароли"),
        "Пароль к корпоративной учётной записи должен содержать не менее 12 символов, включая заглавные и строчные буквы, цифры и специальные символы.",
        "Пароль необходимо менять каждые 90 дней. Повторно использовать последние 5 паролей запрещено.",
        ("h2", "2. Инциденты"),
        "О подозрительных письмах и признаках взлома сотрудник обязан сообщить в службу информационной безопасности по телефону 1234 или на адрес security@example.org в течение 1 часа.",
        ("h2", "3. Съёмные носители"),
        "Использование личных USB-накопителей на рабочих компьютерах запрещено. Для переноса данных используются зашифрованные носители, выданные ИТ-отделом.",
    ],
    "DEMO-FIN-003": [
        ("h1", "Положение о служебных командировках"),
        ("h2", "1. Оформление командировки"),
        "Командировка оформляется приказом руководителя подразделения не позднее чем за 5 рабочих дней до выезда.",
        ("h2", "2. Нормы возмещения расходов"),
        "Суточные и предельные расходы на проживание возмещаются по следующим нормам:",
        [
            ["Направление", "Суточные, руб.", "Проживание, руб. в сутки"],
            ["Москва и Санкт-Петербург", "1000", "7000"],
            ["Другие города России", "700", "4500"],
            ["Зарубежные командировки", "2500", "12000"],
        ],
        ("h2", "3. Авансовый отчёт"),
        "Авансовый отчёт с подтверждающими документами сдаётся в бухгалтерию в течение 3 рабочих дней после возвращения из командировки.",
    ],
}

if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "data" / "demo"
    out.mkdir(parents=True, exist_ok=True)
    for doc_id, blocks in DOCS.items():
        write_docx(out / f"{doc_id}.docx", blocks)
        print("written", out / f"{doc_id}.docx")
