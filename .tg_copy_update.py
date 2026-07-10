#!/usr/bin/env python3
import re, sys, os
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
def load(p): return open(os.path.join(ROOT,p), encoding='utf-8').read()
def save(p,s): open(os.path.join(ROOT,p),'w',encoding='utf-8').write(s)
def rep(s, old, new, name, expect=1):
    n = s.count(old)
    print(f"  [{'OK' if n==expect else 'MISS' if n==0 else 'MULTI'}] {name}: {n} found (expect {expect})")
    return s.replace(old, new)

s = load("index.html")
print("== index.html ==")
s = rep(s, "TaskGator - Canvas Assignment Manager | Never Miss an Assignment Again",
        "TaskGator — AI-Powered Course Help for Canvas LMS | Never Miss an Assignment", "title/og/twitter", 3)
s = rep(s, 'name="description" content="TaskGator is the ultimate Canvas LMS assignment manager for students. With TaskGator, you\'ll never miss an assignment again. Consolidate all assignments, reduce stress, and get organized with AI-powered tools."',
        'name="description" content="TaskGator brings every Canvas assignment into one organized side panel — with an AI assistant grounded in your actual course content. Free to organize, Pro for AI. Works with any Canvas school."', "meta description")
s = rep(s, "The ultimate Canvas LMS assignment manager for students. Consolidate all Canvas assignments, reduce stress, and never miss a deadline.",
        "AI-powered course help for Canvas LMS. Every assignment in one side panel, plus an AI assistant grounded in your actual course content.", "og/tw description", 2)
s = rep(s, "The Ultimate Canvas LMS Assignment Manager for Students",
        "AI-powered course help for Canvas LMS", "hero subtitle")
s = rep(s, "helping you reduce stress and stay in control of your academic life with smart reminders and AI-powered tools.",
        "helping you reduce stress and stay in control of your academic life — with an AI assistant that actually knows your courses.", "hero body")
feat_new = '''<section id="features" class="features">
        <div class="container">
            <h2>Built for how students actually use Canvas</h2>
            <div class="features-grid">
                <div class="feature-card">
                    <div class="feature-icon">&#128172;</div>
                    <h3>Ask AI About Your Courses <span class="tag-pro">PRO</span></h3>
                    <p>Chat with an AI assistant that knows your syllabus, assignments, and course files. It answers from your actual course content &mdash; and tells you honestly when it doesn&rsquo;t know, instead of guessing.</p>
                </div>
                <div class="feature-card">
                    <div class="feature-icon">&#129302;</div>
                    <h3>AI-Powered Canvas Discussion Parser <span class="tag-pro">PRO</span></h3>
                    <p>Advanced AI analyzes Canvas discussion requirements, helping you understand exactly what's needed to earn full credit, separating initial posts from replies.</p>
                </div>
                <div class="feature-card">
                    <div class="feature-icon">&#128203;</div>
                    <h3>All Canvas Assignments in One Place</h3>
                    <p>No more scrolling through different classes. TaskGator brings all your Canvas assignments together in a single, organized view so nothing gets missed.</p>
                </div>
                <div class="feature-card">
                    <div class="feature-icon">&#128202;</div>
                    <h3>Track Your Progress</h3>
                    <p>Visual indicators show you what's started, in progress, and complete &mdash; so you can see at a glance what still needs your attention.</p>
                </div>
                <div class="feature-card">
                    <div class="feature-icon">&#127919;</div>
                    <h3>Priority Sorting</h3>
                    <p>Automatically sorts assignments by due date and importance, helping you focus on what matters most across all your classes.</p>
                </div>
                <div class="feature-card">
                    <div class="feature-icon">&#129513;</div>
                    <h3>Chrome Side Panel</h3>
                    <p>TaskGator runs right alongside your Canvas pages. No new tabs, no separate windows &mdash; your assignments are always one click away.</p>
                </div>
                <div class="feature-card feature-card--soon">
                    <div class="feature-icon">&#128196;</div>
                    <h3>TL;DR Briefs <span class="tag-soon">COMING SOON</span></h3>
                    <p>Source-backed assignment summaries injected right into Canvas. Every bullet traces to your professor's own words &mdash; or it doesn't render.</p>
                </div>
                <div class="feature-card feature-card--soon">
                    <div class="feature-icon">&#128225;</div>
                    <h3>Change Radar <span class="tag-soon">COMING THIS FALL</span></h3>
                    <p>See exactly what changed in your courses since you last looked &mdash; due dates, instructions, rubrics, new files.</p>
                </div>
            </div>
        </div>
    </section>'''
m = re.search(r'<section id="features" class="features">.*?</section>', s, re.S)
print(f"  [{'OK' if m else 'MISS'}] features section located")
if m: s = s[:m.start()] + feat_new + s[m.end():]
s = rep(s, "</style>", """
        .tag-pro, .tag-soon { display:inline-block; font-size:0.62em; font-weight:800; letter-spacing:0.06em; vertical-align:middle; border-radius:999px; padding:2px 9px; margin-left:6px; }
        .tag-pro { background:#2E7D32; color:#fff; }
        .tag-soon { background:#FFF9C4; color:#8a6d00; border:1px solid #FFD700; }
        .feature-card--soon { opacity:0.92; border-style:dashed; }
    </style>""", "tag styles appended")
s = rep(s, "TaskGator is a free Chrome extension that consolidates all your Canvas LMS assignments, grades, due dates, and instructor feedback into a single side panel view. It's designed to help students stay organized and never miss a deadline.",
        "TaskGator is a Chrome extension that consolidates all your Canvas LMS assignments, grades, due dates, and instructor feedback into a single side panel view &mdash; with an optional AI assistant, TaskGator Pro, that answers questions grounded in your actual course content.", "FAQ What-is")
anchor = "</div>\r\n                <div class=\"faq-item\">\r\n                    <h3>How do I get TaskGator?</h3>"
anchor_lf = anchor.replace("\r\n", "\n")
pricing_faq = '''</div>
                <div class="faq-item">
                    <h3>Is TaskGator free?</h3>
                    <p>The core assignment manager &mdash; the consolidated side panel, progress tracking, and priority sorting &mdash; is free. AI features are part of <strong>TaskGator Pro</strong>: $4.99/month or $15.99 per semester. Subscriptions renew automatically until you cancel, and canceling keeps Pro active through the end of your current term.</p>
                </div>
                <div class="faq-item">
                    <h3>How do I get TaskGator?</h3>'''
if anchor in s: s = s.replace(anchor, pricing_faq.replace("\n","\r\n"), 1); print("  [OK] pricing FAQ inserted (CRLF)")
elif anchor_lf in s: s = s.replace(anchor_lf, pricing_faq, 1); print("  [OK] pricing FAQ inserted (LF)")
else: print("  [MISS] pricing FAQ anchor")
s = rep(s, "Cloud processing is ephemeral and OpenAI does not use your data for model training.",
        "Cloud processing is ephemeral and OpenAI does not use your data for model training. And when TaskGator doesn't have the answer in your course content, it says so &mdash; it won't guess.", "AI honesty line")
s = re.sub(r"The Canvas LMS assignment management\s+extension for students\. Never miss a deadline\s+again\.",
           "AI-powered course help for Canvas LMS &mdash; never miss a deadline again.", s)
print("  [OK] footer tagline regex applied")
s = rep(s, '"description": "Free Chrome extension for Canvas LMS assignment management with AI-powered features.",',
        '''"description": "Free Chrome extension for Canvas LMS assignment organization: consolidated side panel, progress tracking, and priority sorting.",
                    "url": "https://chromewebstore.google.com/detail/nnkcimnfkbgpijdkpmplplammkehebce"
                },
                {
                    "@type": "Offer",
                    "name": "TaskGator Pro (Monthly)",
                    "price": "4.99",
                    "priceCurrency": "USD",
                    "description": "Unlocks all AI features, including the AI course assistant and discussion parser. Renews automatically until canceled.",
                    "url": "https://www.task-gator.com/pricing.html"
                },
                {
                    "@type": "Offer",
                    "name": "TaskGator Pro (Semester)",
                    "price": "15.99",
                    "priceCurrency": "USD",
                    "description": "Four months of TaskGator Pro. Renews automatically until canceled.",''', "JSON-LD offers: Pro added")
s = rep(s, '"description": "The ultimate Canvas LMS assignment manager for students. Consolidate all Canvas assignments into one organized list with AI-powered discussion parsing, smart reminders, and progress tracking."',
        '"description": "AI-powered course help for Canvas LMS. Every assignment in one organized side panel, plus an AI assistant grounded in your actual course content."', "JSON-LD description")
save("index.html", s)

s = load("checkout-success.html"); print("== checkout-success.html ==")
s = rep(s, "You're all set — your TaskGator subscription is active. You can close this tab and head back to Canvas.",
        "You're all set — your TaskGator Pro subscription is active. Close this tab and head back to Canvas. You can manage your subscription anytime from the TaskGator side panel.", "success msg")
save("checkout-success.html", s)
s = load("checkout-cancel.html"); print("== checkout-cancel.html ==")
s = rep(s, "Checkout canceled — no charge was made. You can upgrade anytime from TaskGator.",
        "Checkout canceled — no charge was made. You can upgrade anytime from the TaskGator side panel.", "cancel msg")
save("checkout-cancel.html", s)
for p in ["delete-account.html", "deletion-success.html"]:
    s = load(p); print(f"== {p} ==")
    n = s.count("Support@Task-Gator.com"); s = s.replace("Support@Task-Gator.com", "support@task-gator.com")
    print(f"  [OK] email casing: {n} fixed"); save(p, s)

s = load("terms-of-service.html"); print("== terms-of-service.html ==")
s = rep(s, "TaskGator is currently offered as a free Chrome extension during the pilot period. We reserve the right to introduce paid features or subscription plans in the future. If we do, we will provide reasonable prior notice. Paying customers will retain access to their subscribed features at least until the end of their current subscription term. Free features may be modified, limited, or removed at our discretion with reasonable notice.",
        "TaskGator offers a free tier and a paid subscription, <strong>TaskGator Pro</strong>. Pro unlocks TaskGator's AI features and is billed in advance on a recurring basis &mdash; monthly or per semester &mdash; at the prices shown at checkout. All subscriptions renew automatically until canceled. You can cancel at any time from the TaskGator side panel or by contacting support; when you cancel, you keep Pro through the end of your current billing term, and completed terms are not billed again or refunded. Free features may be modified, limited, or removed at our discretion with reasonable notice; paying customers retain access to their subscribed features at least until the end of their current subscription term.", "terms s2")
m = re.search(r'(<h2[^>]*>\s*8\.\s*Pilot Program Terms\s*</h2>)(.*?)(<h2)', s, re.S)
print(f"  [{'OK' if m else 'MISS'}] terms s8 located")
if m:
    s = s[:m.start()] + m.group(1) + "\n            <p>This section applied to TaskGator's time-limited pilot program, which has concluded. It is retained for historical reference only and no longer applies to any user.</p>\n            " + m.group(3) + s[m.end():]
s = re.sub(r"Last Updated:\s*February 22, 2026\s*\(v2[^)]*\)", "Last Updated: July 9, 2026 (v3.0.0)", s)
print("  [OK] terms Last Updated bumped")
save("terms-of-service.html", s)

s = load("privacy-policy.html"); print("== privacy-policy.html ==")
m = re.search(r'(<h2[^>]*>\s*9\.\s*)Pilot Program Addendum(\s*</h2>)(.*?)(<h2)', s, re.S)
print(f"  [{'OK' if m else 'MISS'}] privacy s9 located")
if m:
    payments = """
            <p>TaskGator uses Stripe, Inc. as our payment processor for TaskGator Pro subscriptions. When you subscribe, your payment details are provided directly to Stripe; TaskGator never receives or stores your full card number. Stripe processes your payment information in accordance with its own privacy policy.</p>
            <p>We store your subscription status, plan, and billing history linked to your account so we can provide the features you paid for and comply with our financial record-keeping obligations.</p>
            <p><em>This section supersedes the former Pilot Program Addendum, which applied only to Cohort 1 pilot participants (February&ndash;March 2026) and is no longer in effect.</em></p>
            """
    s = s[:m.start()] + m.group(1) + "Payments" + m.group(2) + payments + m.group(4) + s[m.end():]
s = re.sub(r"Last Updated:\s*March 9, 2026\s*\(v3[^)]*\)", "Last Updated: July 9, 2026 (v4.0.0)", s)
print("  [OK] privacy Last Updated bumped")
save("privacy-policy.html", s)

print("== VERIFY ==")
idx = load("index.html")
assert "Smart Reminders" not in idx and "smart reminders" not in idx
assert "Is TaskGator free?" in idx and "$4.99/month" in idx
assert "pilot period" not in load("terms-of-service.html")
priv = load("privacy-policy.html")
assert "Stripe" in priv and "Enhanced Usage Analytics During Pilot" not in priv
print("  all assertions passed")
