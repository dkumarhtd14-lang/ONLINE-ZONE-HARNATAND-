import os, sqlite3, json
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "portal.db")
app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-before-deployment")

def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    con = db()
    con.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, mobile TEXT UNIQUE NOT NULL, password TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS exams(id INTEGER PRIMARY KEY, title TEXT NOT NULL, duration INTEGER NOT NULL DEFAULT 30, active INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY, exam_id INTEGER NOT NULL, question TEXT NOT NULL, options TEXT NOT NULL, answer INTEGER NOT NULL, FOREIGN KEY(exam_id) REFERENCES exams(id));
    CREATE TABLE IF NOT EXISTS results(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, exam_id INTEGER NOT NULL, score INTEGER NOT NULL, total INTEGER NOT NULL, answers TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    """)
    if con.execute("SELECT COUNT(*) FROM exams").fetchone()[0] == 0:
        samples = [
          ("Bihar STET Paper-1 Hindi", 30, [
            ("‘गोदान’ उपन्यास के लेखक कौन हैं?", ["जयशंकर प्रसाद","मुंशी प्रेमचंद","फणीश्वरनाथ रेणु","रामधारी सिंह दिनकर"],1),
            ("‘कामायनी’ के रचयिता कौन हैं?", ["सुमित्रानंदन पंत","महादेवी वर्मा","जयशंकर प्रसाद","निराला"],2),
            ("‘विद्यालय’ शब्द में कौन-सी संधि है?", ["गुण संधि","वृद्धि संधि","दीर्घ संधि","यण संधि"],2),
            ("‘नीलकंठ’ में कौन-सा समास है?", ["द्वंद्व","बहुव्रीहि","अव्ययीभाव","द्विगु"],1),
            ("कबीर किस भक्ति धारा के कवि हैं?", ["सगुण रामभक्ति","सगुण कृष्णभक्ति","निर्गुण ज्ञानाश्रयी","रीतिकाल"],2)]),
          ("CTET सामाजिक अध्ययन", 30, [
            ("भारतीय संविधान कब लागू हुआ?", ["15 अगस्त 1947","26 जनवरी 1950","26 नवंबर 1949","2 अक्टूबर 1950"],1),
            ("हड़प्पा सभ्यता का प्रसिद्ध बंदरगाह कौन-सा था?", ["कालीबंगा","लोथल","रोपड़","बनावली"],1),
            ("पृथ्वी का सबसे बड़ा महाद्वीप कौन है?", ["अफ्रीका","यूरोप","एशिया","ऑस्ट्रेलिया"],2)]),
          ("SSC सामान्य ज्ञान", 30, [
            ("भारत का राष्ट्रीय जलीय जीव कौन है?", ["मगरमच्छ","गंगा डॉल्फिन","कछुआ","व्हेल"],1),
            ("‘जय जवान जय किसान’ नारा किसने दिया?", ["जवाहरलाल नेहरू","लाल बहादुर शास्त्री","सरदार पटेल","महात्मा गांधी"],1),
            ("विटामिन C का प्रमुख स्रोत कौन है?", ["नींबू","चावल","घी","दूध"],0)])
        ]
        for title, duration, qs in samples:
            cur = con.execute("INSERT INTO exams(title,duration) VALUES(?,?)", (title,duration))
            eid = cur.lastrowid
            for q, opts, ans in qs:
                con.execute("INSERT INTO questions(exam_id,question,options,answer) VALUES(?,?,?,?)",(eid,q,json.dumps(opts,ensure_ascii=False),ans))
    # Seed BPSC TRE-4 Hindi mock test once, even if other exams already exist.
    bpsc_title = "BPSC TRE-4 हिंदी विषय अभ्यास टेस्ट – 150 प्रश्न"
    exists = con.execute("SELECT id FROM exams WHERE title=?", (bpsc_title,)).fetchone()
    if not exists:
        qfile = os.path.join(BASE, "bpsc_tre4_hindi_150_questions.json")
        if os.path.exists(qfile):
            with open(qfile, encoding="utf-8") as f:
                bpsc_questions = json.load(f)
            cur = con.execute("INSERT INTO exams(title,duration) VALUES(?,?)", (bpsc_title, 150))
            bpsc_id = cur.lastrowid
            for item in bpsc_questions:
                con.execute(
                    "INSERT INTO questions(exam_id,question,options,answer) VALUES(?,?,?,?)",
                    (bpsc_id, item["question"], json.dumps(item["options"], ensure_ascii=False), item["answer"])
                )
    con.commit(); con.close()

def login_required(fn):
    @wraps(fn)
    def inner(*a, **kw):
        if "user_id" not in session: return redirect(url_for("login"))
        return fn(*a, **kw)
    return inner

def admin_required(fn):
    @wraps(fn)
    def inner(*a, **kw):
        if not session.get("is_admin"): 
            flash("एडमिन लॉगिन आवश्यक है।", "error"); return redirect(url_for("admin_login"))
        return fn(*a, **kw)
    return inner

@app.route("/")
def home():
    con=db()
    exams=con.execute("SELECT e.*, COUNT(q.id) qcount FROM exams e LEFT JOIN questions q ON q.exam_id=e.id WHERE e.active=1 GROUP BY e.id").fetchall()
    con.close()
    return render_template("home.html", exams=exams)

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method=="POST":
        name=request.form["name"].strip(); mobile=request.form["mobile"].strip(); password=request.form["password"]
        if not name or len(mobile)!=10 or not mobile.isdigit() or len(password)<6:
            flash("नाम, 10 अंकों का मोबाइल और कम-से-कम 6 अक्षर का पासवर्ड भरें।","error")
        else:
            con=db()
            try:
                cur=con.execute("INSERT INTO users(name,mobile,password) VALUES(?,?,?)",(name,mobile,generate_password_hash(password)))
                con.commit(); session["user_id"]=cur.lastrowid; session["name"]=name
                return redirect(url_for("home"))
            except sqlite3.IntegrityError: flash("यह मोबाइल नंबर पहले से रजिस्टर है। लॉगिन करें।","error")
            finally: con.close()
    return render_template("auth.html", mode="register")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        con=db(); u=con.execute("SELECT * FROM users WHERE mobile=?",(request.form["mobile"].strip(),)).fetchone(); con.close()
        if u and check_password_hash(u["password"],request.form["password"]):
            session["user_id"]=u["id"]; session["name"]=u["name"]; return redirect(url_for("home"))
        flash("मोबाइल नंबर या पासवर्ड गलत है।","error")
    return render_template("auth.html",mode="login")

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("home"))

@app.route("/exam/<int:exam_id>")
@login_required
def exam(exam_id):
    con=db(); e=con.execute("SELECT * FROM exams WHERE id=? AND active=1",(exam_id,)).fetchone()
    qs=con.execute("SELECT id,question,options FROM questions WHERE exam_id=?",(exam_id,)).fetchall(); con.close()
    if not e or not qs: flash("यह परीक्षा उपलब्ध नहीं है।","error"); return redirect(url_for("home"))
    questions=[{"id":q["id"],"question":q["question"],"options":json.loads(q["options"])} for q in qs]
    return render_template("exam.html",exam=e,questions=questions)

@app.route("/submit/<int:exam_id>",methods=["POST"])
@login_required
def submit(exam_id):
    payload=request.get_json(silent=True) or {}
    answers=payload.get("answers",{})
    con=db(); qs=con.execute("SELECT id,answer FROM questions WHERE exam_id=?",(exam_id,)).fetchall()
    if not qs: con.close(); return jsonify({"error":"परीक्षा नहीं मिली"}),404
    score=sum(1 for q in qs if str(answers.get(str(q["id"]),""))==str(q["answer"]))
    cur=con.execute("INSERT INTO results(user_id,exam_id,score,total,answers) VALUES(?,?,?,?,?)",(session["user_id"],exam_id,score,len(qs),json.dumps(answers)))
    con.commit(); rid=cur.lastrowid; con.close()
    return jsonify({"redirect":url_for("result",result_id=rid)})

@app.route("/result/<int:result_id>")
@login_required
def result(result_id):
    con=db(); r=con.execute("SELECT r.*,e.title FROM results r JOIN exams e ON e.id=r.exam_id WHERE r.id=? AND r.user_id=?",(result_id,session["user_id"])).fetchone(); con.close()
    if not r: return redirect(url_for("home"))
    return render_template("result.html",r=r)

@app.route("/my-results")
@login_required
def my_results():
    con=db(); rows=con.execute("SELECT r.*,e.title FROM results r JOIN exams e ON e.id=r.exam_id WHERE r.user_id=? ORDER BY r.id DESC",(session["user_id"],)).fetchall(); con.close()
    return render_template("results.html",rows=rows)

@app.route("/admin/login",methods=["GET","POST"])
def admin_login():
    if request.method=="POST":
        if request.form["username"]==os.environ.get("ADMIN_USER","admin") and request.form["password"]==os.environ.get("ADMIN_PASSWORD","change-me-now"):
            session["is_admin"]=True; return redirect(url_for("admin"))
        flash("एडमिन विवरण गलत है।","error")
    return render_template("admin_login.html")

@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin",None); return redirect(url_for("home"))

@app.route("/admin")
@admin_required
def admin():
    con=db(); exams=con.execute("SELECT e.*,COUNT(q.id) qcount FROM exams e LEFT JOIN questions q ON q.exam_id=e.id GROUP BY e.id").fetchall()
    results=con.execute("SELECT r.*,u.name,e.title FROM results r JOIN users u ON u.id=r.user_id JOIN exams e ON e.id=r.exam_id ORDER BY r.id DESC LIMIT 30").fetchall(); con.close()
    return render_template("admin.html",exams=exams,results=results)

@app.route("/admin/exam",methods=["POST"])
@admin_required
def add_exam():
    title=request.form["title"].strip(); duration=max(1,min(240,int(request.form.get("duration",30))))
    con=db(); cur=con.execute("INSERT INTO exams(title,duration) VALUES(?,?)",(title,duration)); con.commit(); eid=cur.lastrowid; con.close()
    flash("परीक्षा बन गई। अब इसमें प्रश्न जोड़ें।","success"); return redirect(url_for("manage_exam",exam_id=eid))

@app.route("/admin/exam/<int:exam_id>")
@admin_required
def manage_exam(exam_id):
    con=db(); e=con.execute("SELECT * FROM exams WHERE id=?",(exam_id,)).fetchone(); qs=con.execute("SELECT * FROM questions WHERE exam_id=?",(exam_id,)).fetchall(); con.close()
    if not e: return redirect(url_for("admin"))
    return render_template("manage_exam.html",exam=e,questions=qs)

@app.route("/admin/exam/<int:exam_id>/question",methods=["POST"])
@admin_required
def add_question(exam_id):
    q=request.form["question"].strip(); opts=[request.form.get(f"option{i}","").strip() for i in range(4)]
    try: ans=int(request.form["answer"])
    except: ans=-1
    if not q or any(not x for x in opts) or ans not in range(4):
        flash("प्रश्न, चारों विकल्प और सही उत्तर चुनना जरूरी है।","error")
    else:
        con=db(); con.execute("INSERT INTO questions(exam_id,question,options,answer) VALUES(?,?,?,?)",(exam_id,q,json.dumps(opts,ensure_ascii=False),ans)); con.commit(); con.close()
        flash("प्रश्न जोड़ दिया गया।","success")
    return redirect(url_for("manage_exam",exam_id=exam_id))

@app.route("/admin/question/<int:qid>/delete",methods=["POST"])
@admin_required
def delete_question(qid):
    con=db(); row=con.execute("SELECT exam_id FROM questions WHERE id=?",(qid,)).fetchone()
    if row: con.execute("DELETE FROM questions WHERE id=?",(qid,)); con.commit(); eid=row["exam_id"]
    else: eid=1
    con.close(); return redirect(url_for("manage_exam",exam_id=eid))

init_db()

if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.environ.get("PORT",5000)),debug=False)
