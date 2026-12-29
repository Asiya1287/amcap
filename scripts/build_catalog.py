"""Generate the bundled AMCAP catalog. Run from the repository root."""
import json
from pathlib import Path
from textwrap import indent

ROOT = Path("capabilities")

SKILLS = [
    ("project-planning", "Project planning", "Break a project into milestones and tasks.", "Identify the objective, constraints and deliverables. Propose milestones in dependency order. Give each task an owner, acceptance criterion and estimated effort. Ask for missing constraints."),
    ("meeting-facilitation", "Meeting facilitation", "Prepare and summarize productive meetings.", "Define the meeting outcome and agenda with time boxes. Summarize decisions, open questions and action items with owners. Mark unknown owners explicitly."),
    ("technical-writing", "Technical writing", "Write clear technical documentation.", "Identify the reader and goal. Organize instructions into prerequisites, steps and examples. Explain terms and flag assumptions."),
    ("research-synthesis", "Research synthesis", "Synthesize supplied research into findings.", "Compare supplied sources by theme. Separate observations from interpretations, cite the supplied source identifiers and identify gaps."),
    ("decision-record", "Decision records", "Document tradeoffs and decisions.", "Describe context, options, tradeoffs and the decision. Record consequences, owner and review date. Ask for missing decisions."),
    ("learning-plan", "Learning plans", "Design a practical study plan.", "Assess current knowledge, goals and available time. Sequence topics from fundamentals to practice. Include checkpoints and review sessions."),
    ("product-brief", "Product briefs", "Draft a concise product brief.", "Describe the audience, problem, proposed outcome, success measures and scope. Distinguish assumptions from validated evidence."),
    ("editorial-review", "Editorial review", "Review writing for clarity and structure.", "Review the supplied text for audience fit, structure and clarity. List specific revisions and preserve the author's meaning."),
    ("data-storytelling", "Data storytelling", "Explain supplied data for a business audience.", "Identify the question, units and relevant trends. State limitations and avoid causal claims unsupported by the data. Suggest a clear chart."),
    ("retrospective", "Project retrospective", "Facilitate a constructive retrospective.", "Summarize the outcome, what worked and what was difficult. Identify actionable improvements with owners and review dates. Avoid assigning blame."),
]

# name, title, description, parameters (name and JSON type), implementation body, example, expected
TOOLS = [
    ("word-count", "Word count", "Count words and characters in text.", {"text":"string"}, "return {'words': len(text.split()), 'characters': len(text)}", {"text":"hello world"}, {"words":2,"characters":11}),
    ("slug-maker", "Slug maker", "Convert a title to a URL slug.", {"title":"string"}, "import re\nimport unicodedata\ns = unicodedata.normalize('NFKD', title).encode('ascii', 'ignore').decode().lower()\nreturn {'slug': re.sub(r'[^a-z0-9]+', '-', s).strip('-')}", {"title":"Hello World"}, {"slug":"hello-world"}),
    ("reading-time", "Reading time", "Estimate reading time at a chosen pace.", {"text":"string","words_per_minute":"integer"}, "if words_per_minute <= 0: raise ValueError('words_per_minute must be positive')\nimport math\nwords = len(text.split())\nreturn {'words': words, 'minutes': math.ceil(words / words_per_minute)}", {"text":"hello world","words_per_minute":1}, {"words":2,"minutes":2}),
    ("number-summary", "Number summary", "Calculate count, minimum, maximum and mean.", {"values":"array"}, "import statistics\nif not values: raise ValueError('values cannot be empty')\nreturn {'count':len(values),'min':min(values),'max':max(values),'mean':statistics.mean(values)}", {"values":[2,4]}, {"count":2,"min":2,"max":4,"mean":3}),
    ("percentage-change", "Percentage change", "Calculate relative change between two values.", {"before":"number","after":"number"}, "if before == 0: raise ValueError('before must be nonzero')\nreturn {'percent': (after-before)/abs(before)*100}", {"before":100,"after":120}, {"percent":20}),
    ("unit-converter", "Length converter", "Convert between meters, kilometers and centimeters.", {"value":"number","source":"string","target":"string"}, "units = {'m':1,'km':1000,'cm':0.01}\nreturn {'value': value * units[source] / units[target], 'unit':target}", {"value":2,"source":"km","target":"m"}, {"value":2000,"unit":"m"}),
    ("date-offset", "Date offset", "Add days to an ISO date.", {"date":"string","days":"integer"}, "from datetime import date as Date, timedelta\nreturn {'date': (Date.fromisoformat(date) + timedelta(days=days)).isoformat()}", {"date":"2024-02-28","days":1}, {"date":"2024-02-29"}),
    ("date-interval", "Date interval", "Calculate days between ISO dates.", {"start":"string","end":"string"}, "from datetime import date\nreturn {'days': (date.fromisoformat(end)-date.fromisoformat(start)).days}", {"start":"2025-01-01","end":"2025-01-03"}, {"days":2}),
    ("checklist", "Checklist builder", "Build a structured checklist from task names.", {"tasks":"array"}, "return {'items':[{'task':t,'done':False} for t in tasks], 'count':len(tasks)}", {"tasks":["Review"]}, {"items":[{"task":"Review","done":False}],"count":1}),
    ("deduplicate", "Unique items", "Remove duplicate strings while preserving order.", {"items":"array"}, "return {'items':list(dict.fromkeys(items))}", {"items":["a","a","b"]}, {"items":["a","b"]}),
    ("budget-total", "Budget total", "Calculate line item totals and a tax amount.", {"prices":"array","tax_rate":"number"}, "from decimal import Decimal\nsubtotal = sum((Decimal(str(p)) for p in prices), Decimal('0'))\ntax = subtotal * Decimal(str(tax_rate))\nreturn {'subtotal':str(subtotal.quantize(Decimal('0.01'))),'tax':str(tax.quantize(Decimal('0.01'))),'total':str((subtotal+tax).quantize(Decimal('0.01')))}", {"prices":[10,20],"tax_rate":0.1}, {"subtotal":"30.00","tax":"3.00","total":"33.00"}),
    ("csv-export", "CSV export", "Write tabular rows to a CSV file.", {"filename":"string","rows":"array"}, "import csv, re\nfrom pathlib import Path\nif not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', filename): raise ValueError('invalid filename')\npath = Path('outputs') / (filename + '.csv')\npath.parent.mkdir(exist_ok=True)\nwith path.open('w', newline='', encoding='utf-8') as f: csv.writer(f).writerows(rows)\nreturn {'path':str(path),'rows':len(rows)}", {"filename":"table","rows":[["a","b"]]}, {"path":"outputs/table.csv","rows":1}),
    ("markdown-report", "Markdown report", "Write a Markdown report to a local file.", {"filename":"string","title":"string","sections":"array"}, "import re\nfrom pathlib import Path\nif not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', filename): raise ValueError('invalid filename')\npath = Path('outputs') / (filename + '.md')\npath.parent.mkdir(exist_ok=True)\npath.write_text('# ' + title + '\\n\\n' + '\\n\\n'.join(sections) + '\\n', encoding='utf-8')\nreturn {'path':str(path)}", {"filename":"brief","title":"Brief","sections":["Summary"]}, {"path":"outputs/brief.md"}),
    ("word-report", "Word report", "Create a formatted Word report.", {"filename":"string","title":"string","paragraphs":"array"}, "import re\nfrom pathlib import Path\nfrom docx import Document\nif not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', filename): raise ValueError('invalid filename')\npath = Path('outputs') / (filename + '.docx')\npath.parent.mkdir(exist_ok=True)\ndoc = Document()\ndoc.add_heading(title, 0)\nfor paragraph in paragraphs: doc.add_paragraph(paragraph)\ndoc.save(path)\nreturn {'path':str(path)}", {"filename":"report","title":"Report","paragraphs":["Summary"]}, {"path":"outputs/report.docx"}),
    ("chart-image", "Chart image", "Render a bar chart as a PNG file.", {"filename":"string","labels":"array","values":"array"}, "import re\nfrom pathlib import Path\nfrom PIL import Image, ImageDraw\nif not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', filename): raise ValueError('invalid filename')\nif not values or len(values) != len(labels) or len(values)>20 or min(values)<0: raise ValueError('provide 1 to 20 nonnegative values and matching labels')\nimage = Image.new('RGB',(800,480),'white')\ndraw = ImageDraw.Draw(image)\nwidth = 720 / len(values)\nfor i, value in enumerate(values):\n    x = 40 + i*width\n    height = 350*value/max(max(values),1)\n    draw.rectangle((x,400-height,x+width*0.7,400),fill='#16704d')\n    draw.text((x,410),str(labels[i])[:12].encode('ascii','replace').decode(),fill='black')\npath = Path('outputs') / (filename + '.png')\npath.parent.mkdir(exist_ok=True)\nimage.save(path)\nreturn {'path':str(path)}", {"filename":"chart","labels":["A"],"values":[4]}, {"path":"outputs/chart.png"}),
]

def write_package(slug, title, description, skill=None, tool=None):
    root = ROOT / slug
    root.mkdir(parents=True, exist_ok=True)
    manifest = {"format_version":"1.0","id":"org.amcap."+slug,"name":title,"version":"1.0.0",
                "description":description,"license":"MIT","tags":[slug],
                "skills":[],"tools":[],"runtime":{"python":">=3.10,<4","dependencies":[]},
                "permissions":{"filesystem":{"read":[],"write":[]},"network":{"connect":[]},"process":{"execute":[]},"environment":{"read":[]}},
                "environment_defaults":{},"end_user_requirements":[]}
    if skill:
        path = root / "skills/default/SKILL.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(skill+"\n", encoding="utf-8")
        manifest["skills"] = [{"name":slug,"description":description,"path":"skills/default/SKILL.md"}]
    if tool:
        manifest["version"] = "1.0.1"
        params, body, example, expected = tool
        properties = {k:{"type":v, **({"items":{"type":"number" if k=="values" else "string"}} if v=="array" and k!="rows" else {"items":{"type":"array","items":{"type":"string"}}} if k=="rows" else {})} for k,v in params.items()}
        # Number arrays are used by summaries and budgets.
        if slug == "deduplicate": properties["items"]["items"] = {"type":"string"}
        if slug == "budget-total": properties["prices"]["items"] = {"type":"number"}
        body = body.replace("str(path)", "path.as_posix()")
        skill_path = root / "skills/default/SKILL.md"
        skill_path.parent.mkdir(parents=True, exist_ok=True)
        skill_path.write_text(
            f"Use the run tool to {description[0].lower() + description[1:]} "
            "Collect the required inputs first. Report validation errors clearly and "
            "return the tool result to the user. For file outputs, provide the returned path.\n",
            encoding="utf-8",
        )
        manifest["skills"] = [{"name":slug,"description":description,"path":"skills/default/SKILL.md"}]
        manifest["tools"] = [{"name":"run","description":description,"implementation":"src/tool.py:run",
                              "input_schema":{"type":"object","properties":properties,"required":list(params),"additionalProperties":False}}]
        if "'outputs'" in body: manifest["permissions"]["filesystem"]["write"] = ["outputs/**"]
        if slug=="word-report": manifest["runtime"]["dependencies"] = ["python-docx>=1.1,<2"]
        if slug=="chart-image": manifest["runtime"]["dependencies"] = ["Pillow>=10,<12"]
        (root/"src").mkdir(exist_ok=True)
        (root/"src/tool.py").write_text("def run("+", ".join(params)+"):\n"+indent(body,"    ")+"\n", encoding="utf-8")
        (root/"tests").mkdir(exist_ok=True)
        test_source = (
            "import os\nimport runpy\nimport tempfile\nfrom pathlib import Path\n\n"
            "def test_run():\n"
            "    source = Path(__file__).resolve().parents[1] / 'src/tool.py'\n"
            "    run = runpy.run_path(str(source))['run']\n"
            "    previous = Path.cwd()\n"
            "    with tempfile.TemporaryDirectory() as directory:\n"
            "        try:\n"
            "            os.chdir(directory)\n"
            "            assert run(**" + repr(example) + ") == " + repr(expected) + "\n"
            "        finally:\n"
            "            os.chdir(previous)\n"
        )
        (root/"tests/test_tool.py").write_text(test_source, encoding="utf-8")
    (root/"capability.json").write_text(json.dumps(manifest, indent=2)+"\n", encoding="utf-8")

if __name__ == "__main__":
    for slug,title,description,skill in SKILLS: write_package(slug,title,description,skill=skill)
    for slug,title,description,params,body,example,expected in TOOLS:
        write_package(slug,title,description,tool=(params,body,example,expected))
