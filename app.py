"""Proofr Outreach — founder discovery and personalised outreach prototype.

Run: pip install -r requirements.txt && streamlit run app.py
All email discovery is limited to permitted public company pages. No real email
is transmitted. DNS MX is not proof that an individual mailbox exists.
"""
from __future__ import annotations
from pathlib import Path
import io
from datetime import datetime

import pandas as pd
import streamlit as st

from data import STARTUPS, KNOWN_SKILLS
from matching import normalise_terms, score_founder, make_email, extract_cv_facts
from storage import (
    save_outreach, load_outreach, update_outreach,
    save_founder_contact, get_founder_contact, load_founder_contacts,
)
from email_research import (
    valid_email_syntax, valid_source_url, check_mx, email_domain,
    discover_public_emails,
)

st.set_page_config(
    page_title="Proofr | Founder Outreach",
    page_icon="✳️",
    layout="wide",
    initial_sidebar_state="expanded",
)



# ------------------------------ Design system ------------------------------

def load_styles():
    css_path = Path(__file__).parent / "styles.css"

    if not css_path.exists():
        st.warning("Design stylesheet not found: styles.css")
        return

    css = css_path.read_text(encoding="utf-8")
    st.markdown(
        f"<style>{css}</style>",
        unsafe_allow_html=True,
    )


load_styles()

# ------------------------------ Session state ------------------------------
DEFAULT_PROFILE = {
    "name": "", "education": "", "experience": "", "skills": "",
    "interests": "", "career_goals": "", "cv_text": "",
}
for key, value in {
    "profile": DEFAULT_PROFILE.copy(),
    "selected_company": STARTUPS[0]["company"] if STARTUPS else "",
    "page": "Discover",
    "scan_results": {},
    "scan_company": "",
    "pending_cv_facts": None,
}.items():
    if key not in st.session_state:
        st.session_state[key] = value

PAGES = ["Background", "Discover", "Founder profile", "Outreach CRM"]

# ------------------------------ Helpers ------------------------------------
def set_page(page: str):
    st.session_state.page = page


def open_founder(company: str):
    st.session_state.selected_company = company
    st.session_state.page = "Founder profile"


def save_profile_and_continue():
    p = st.session_state.profile
    fields = {
        "name": "p_name", "education": "p_education", "experience": "p_experience",
        "skills": "p_skills", "interests": "p_interests", "career_goals": "p_goals",
    }
    for field, key in fields.items():
        p[field] = st.session_state.get(key, p.get(field, ""))
    st.session_state.profile = p
    if not any(p.get(k, "").strip() for k in ("skills", "interests", "experience", "education")):
        st.session_state.profile_error = (
            "Add at least one skill, interest, project, or education detail "
            "to generate useful matches."
        )
    else:
        st.session_state.profile_error = ""
        st.session_state.page = "Discover"


def read_cv(uploaded):
    if not uploaded:
        return ""
    raw = uploaded.getvalue()
    try:
        if uploaded.name.lower().endswith(".pdf"):
            from pypdf import PdfReader
            return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(raw)).pages)
        if uploaded.name.lower().endswith(".docx"):
            from docx import Document
            return "\n".join(p.text for p in Document(io.BytesIO(raw)).paragraphs)
        return raw.decode("utf-8", errors="ignore")
    except Exception as exc:
        st.error(f"Could not read CV: {type(exc).__name__}")
        return ""


def apply_cv_facts():
    facts = st.session_state.get("pending_cv_facts") or {}
    p = st.session_state.profile.copy()
    for key in ("skills", "education", "experience"):
        if facts.get(key):
            p[key] = facts[key]
    st.session_state.profile = p
    for field, key in (
        ("skills", "p_skills"),
        ("education", "p_education"),
        ("experience", "p_experience"),
    ):
        if facts.get(field):
            st.session_state[key] = facts[field]


def build_ranked():
    rows = []
    for startup in STARTUPS:
        score, hits, reason = score_founder(st.session_state.profile, startup)
        rows.append({**startup, "score": score, "hits": hits, "reason": reason})
    return sorted(rows, key=lambda row: (row["score"], row["company"]), reverse=True)


# ------------------------------ Sidebar ------------------------------------
with st.sidebar:
    st.markdown(
        "<div style='font-size:1.2rem;font-weight:850;margin:6px 0 2px'>"
        "✳ Proofr Outreach</div>",
        unsafe_allow_html=True,
    )
    st.caption("Founder discovery workspace")
    st.markdown("---")
    st.markdown("**WORKSPACE**")

    for page in PAGES:
        icon = {
            "Background": "◉",
            "Discover": "⌕",
            "Founder profile": "◎",
            "Outreach CRM": "▦",
        }[page]
        if st.button(
            f"{icon}  {page}",
            key=f"nav_{page}",
            use_container_width=True,
            type="primary" if st.session_state.page == page else "secondary",
        ):
            set_page(page)
            st.rerun()

    st.markdown("---")
    contact_count = len(load_founder_contacts())
    activity_count = len(load_outreach())
    st.metric("Startup universe", len(STARTUPS))
    st.metric("Sourced contacts", contact_count)
    st.metric("CRM activities", activity_count)
    st.markdown("---")
    st.caption("**Safety mode**")
    st.caption(
        "Public-page discovery only. No real founder emails are sent. "
        "Test sends are simulated."
    )
    st.caption("Local prototype · SQLite storage")

# ------------------------------ Header -------------------------------------
st.markdown("""
<div class="hero">
  <div class="eyebrow">Your next opportunity starts with a relevant conversation</div>
  <h1>Find the right founder.<br>Make the first message count.</h1>
  <p>Build your profile, discover high-fit Indian startups, research public contacts
  and draft thoughtful outreach.</p>
</div>
""", unsafe_allow_html=True)

profile = st.session_state.profile
ranked = build_ranked()
by_company = {row["company"]: row for row in ranked}

# ------------------------------ Background ---------------------------------
if st.session_state.page == "Background":
    st.markdown(
        '<div class="section-kicker">Step 01 · Your context</div>',
        unsafe_allow_html=True,
    )
    st.title("Build your profile")
    st.write(
        "Tell us what you have worked on and what kind of team you want to join. "
        "Your profile powers matching and personalisation."
    )

    left, right = st.columns([1.08, .92], gap="large")
    with left:
        st.markdown("#### About you")
        st.text_input(
            "Full name", value=profile["name"], key="p_name",
            placeholder="e.g. Aditi Sharma",
        )
        st.text_area(
            "Education", value=profile["education"], key="p_education",
            height=100,
            placeholder="B.Tech Computer Science · DBMS · Operating Systems",
        )
        st.text_area(
            "Projects & experience", value=profile["experience"],
            key="p_experience", height=135,
            placeholder="Built a Java database engine, REST APIs, React dashboard...",
        )

    with right:
        st.markdown("#### Your direction")
        st.text_area(
            "Skills", value=profile["skills"], key="p_skills", height=100,
            placeholder="Java, Python, React, SQL, APIs",
        )
        st.text_area(
            "Interests", value=profile["interests"], key="p_interests",
            height=100,
            placeholder="Developer tools, fintech, SaaS, backend engineering",
        )
        st.text_area(
            "What are you looking for?", value=profile["career_goals"],
            key="p_goals", height=100,
            placeholder="Early-stage team, product ownership, backend / full-stack role",
        )

    with st.expander("Import from CV (optional)", expanded=False):
        uploaded = st.file_uploader(
            "Upload PDF, DOCX or TXT",
            type=["pdf", "docx", "txt"],
            key="cv_upload",
        )
        if uploaded:
                if st.button("Extract information from CV", key="extract_cv"):
                    cv_text = read_cv(uploaded)

                    if cv_text:
                        st.session_state.pending_cv_facts = extract_cv_facts(
                            cv_text, KNOWN_SKILLS
                        )

                facts = st.session_state.get("pending_cv_facts")

                if facts:
                    st.write("**Skills detected:**", facts["skills"] or "None")

                    st.text_area(
                        "Education lines",
                        facts["education"],
                        height=90,
                        disabled=True,
                    )

                    st.text_area(
                        "Project / experience lines",
                        facts["experience"],
                        height=120,
                        disabled=True,
                    )

                    st.button(
                        "Apply detected facts",
                        on_click=apply_cv_facts,
                        key="apply_cv",
                    )
              

    if st.session_state.get("profile_error"):
        st.warning(st.session_state.profile_error)

    st.button(
        "Save profile & find founders →",
        type="primary",
        on_click=save_profile_and_continue,
        use_container_width=True,
    )
    st.caption(
        "Your CV is parsed locally by lightweight keyword rules. "
        "No external AI API is called."
    )

# ------------------------------ Discover -----------------------------------
elif st.session_state.page == "Discover":
    st.markdown(
        '<div class="section-kicker">Step 02 · Opportunity discovery</div>',
        unsafe_allow_html=True,
    )
    st.title("Founders worth reaching out to")
    st.write(
        "Ranked by overlap between your background and each startup's "
        "product and engineering context."
    )

    skills_count = len(
        normalise_terms(
            profile.get("skills", "") + "," + profile.get("interests", "")
        )
    )
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Startups in sample", len(STARTUPS))
    c2.metric("Profile signals", skills_count)
    c3.metric("Top match", f"{ranked[0]['score']}%" if ranked else "—")
    c4.metric("Sourced contacts", len(load_founder_contacts()))

    search_col, sector_col, score_col = st.columns([1.6, 1, 1])
    search = search_col.text_input(
    "Search companies or founders",
    placeholder="Search companies, founders, sectors...",
    label_visibility="collapsed",
)
    sectors = ["All sectors"] + sorted({row["sector"] for row in ranked})
    sector = sector_col.selectbox("Sector", sectors)
    min_score = score_col.select_slider(
        "Minimum match",
        options=[0, 10, 20, 30, 40, 50, 60, 70, 80],
        value=0,
    )

    visible = [
        row for row in ranked
        if row["score"] >= min_score
        and (sector == "All sectors" or row["sector"] == sector)
        and (
            not search.strip()
            or search.strip().casefold() in " ".join(
                    [
                        row["company"],
                        row["founder"],
                        row["sector"],
                        row["city"],
                    ]
            ).casefold()
)
    ]

    st.caption(
        f"Showing {len(visible)} of {len(STARTUPS)} founders · "
        "Select a profile to see the match reasoning"
    )

    if not any(
        profile.get(k, "").strip()
        for k in ("skills", "interests", "experience", "education")
    ):
        st.info(
            "Add your background first for meaningful personalised ranking. "
            "The sample is still browsable."
        )

    for row in visible:
        with st.container(border=True):
            col_a, col_b, col_c = st.columns(
                [4.7, 1.1, 1.2],
                vertical_alignment="center",
            )
            with col_a:
                st.markdown(f"**{row['founder']}**  ·  {row['role']}")
                st.markdown(f"### {row['company']}")
                st.caption(
                    f"{row['sector']}  ·  {row['city']}  ·  Founded {row['founded']}"
                )
                st.write(row["reason"])
                st.caption(
                    "Stack / product signals: " + " · ".join(row["tech_stack"][:5])
                )
            with col_b:
                st.metric("Match", f"{row['score']}%")
            with col_c:
                st.button(
                    "View profile →",
                    key=f"profile_{row['company']}",
                    type="primary",
                    use_container_width=True,
                    on_click=open_founder,
                    args=(row["company"],),
                )

    if not visible:
        st.info("No results for these filters. Try a broader search or lower the match threshold.")

    with st.expander("How matching works"):
        st.markdown("""
        **Explainable weighted keyword matching (0–100):**
        skills overlap up to 45 points, interests up to 30,
        project/experience overlap up to 15, and education overlap up to 10.
        Every match is shown as a reason. This is a transparent baseline,
        not an embedding or LLM similarity score.
        """)

    st.button("Edit my background", on_click=set_page, args=("Background",))

# ------------------------------ Founder profile ---------------------------
elif st.session_state.page == "Founder profile":
    st.markdown(
        '<div class="section-kicker">Step 03 · Research & personalise</div>',
        unsafe_allow_html=True,
    )

    company_names = list(by_company)
    current = (
        st.session_state.selected_company
        if st.session_state.selected_company in by_company
        else company_names[0]
    )
    selected = st.selectbox(
        "Selected founder",
        company_names,
        index=company_names.index(current),
        key="profile_company_picker",
    )
    st.session_state.selected_company = selected
    item = by_company[selected]
    contact = get_founder_contact(item["founder"], item["company"])

    head_l, head_r = st.columns([3, 1])
    with head_l:
        st.title(item["founder"])
        st.markdown(
            f"**{item['role']} at {item['company']}** · "
            f"{item['sector']} · {item['city']}"
        )
    with head_r:
        st.metric("Your match", f"{item['score']}%")

    st.write(item["reason"])

    profile_tab, email_tab, discovery_tab = st.tabs(
        ["Founder & company", "Email studio", "Find public email"]
    )

    with profile_tab:
        left, right = st.columns(2)
        with left:
            st.markdown("#### Founder background")
            st.write(item["founder_background"])
            st.markdown(
                f"[Founder biography source ↗]({item['founder_source']})"
            )
            st.markdown("#### Company context")
            st.write(item["key_facts"])
            st.caption(f"Founded {item['founded']} · {item['city']}")

        with right:
            st.markdown("#### Product & engineering signals")
            st.write(" · ".join(item["tech_stack"]))
            st.markdown("#### Public links")
            st.markdown(f"- [Company website ↗]({item['source']})")
            st.markdown(f"- [Founder / company profile source ↗]({item['founder_source']})")

            if item.get("linkedin"):
                st.markdown(f"- [Company LinkedIn ↗]({item['linkedin']})")

        st.markdown("#### Contact status")
        if contact:
            st.success(f"{contact['email']} · {contact['mx_status']}")
            st.caption(
                f"Evidence: {contact['source_url']} · {contact['source_type']}"
            )
        else:
            st.info(
                "No source-backed contact saved yet. Use Find public email "
                "to scan the official website."
            )

    with email_tab:
        st.markdown("#### A thoughtful first message")
        st.caption(
            "Draft uses the candidate profile and visible company facts. "
            "Edit it before logging a test."
        )

        subject_default, body_default = make_email(
            profile, item, item["reason"]
        )
        to_value = contact["email"] if contact else "No public address found yet"
        st.text_input("To", value=to_value, disabled=True)
        subject = st.text_input(
            "Subject", value=subject_default, key=f"subject_{selected}"
        )
        body = st.text_area(
            "Email body", value=body_default, height=260,
            key=f"body_{selected}",
        )
        st.text_input(
            "Your own test inbox",
            placeholder="you@example.com",
            key=f"test_inbox_{selected}",
        )
        st.caption(
            "Test send is simulated. No SMTP connection or real email transmission is configured."
        )

        if st.button(
            "Simulate test send",
            type="primary",
            key=f"test_send_{selected}",
        ):
            test_email = st.session_state.get(
                f"test_inbox_{selected}", ""
            ).strip()
            if not valid_email_syntax(test_email):
                st.error("Enter your own valid-looking test inbox address.")
            else:
                save_outreach(
                    item["founder"], item["company"], test_email,
                    subject, body, "Test simulated",
                    "Simulation only — no message was transmitted.",
                )
                st.success("Test activity logged. No email was sent.")

        if st.button("Save draft to outreach CRM", key=f"save_draft_{selected}"):
            save_outreach(
                item["founder"], item["company"],
                contact["email"] if contact else "",
                subject, body, "Draft ready", "Draft saved locally; not sent.",
            )
            st.success("Draft saved to the CRM.")

    with discovery_tab:
        st.markdown("#### Discover emails published on the company website")
        st.info(
            "Scans up to 8 permitted public HTML pages on the company's "
            "own website. Checks robots.txt, records the exact source page, "
            "and does not guess email addresses."
        )

        website = st.text_input(
            "Company website",
            value=item["source"],
            key=f"scan_url_{selected}",
        )

        if st.button(
            "Scan public website",
            type="primary",
            key=f"scan_{selected}",
        ):
            st.session_state.scan_results = {}
            st.session_state.scan_company = selected

            if not valid_source_url(website):
                st.error("Enter a valid company website URL.")

            else:
                with st.spinner(
                    "Checking robots.txt and permitted public pages..."
                ):
                    result = discover_public_emails(
                        website=website,
                        founder_name=item["founder"],
                        max_pages=8,
                    )

                st.session_state.scan_results = result

        result = (
            st.session_state.scan_results
            if st.session_state.scan_company == selected
            else {}
        )

        if result:
            if result.get("skipped"):
                st.warning(result["skipped"])

            else:
                st.success(
                    f"Scanned {result.get('pages_scanned', 0)} HTML page(s). "
                    f"Made {result.get('requests_made', 0)} page request(s). "
                    f"Found {len(result.get('candidates', []))} candidate address(es)."
                )

                if result.get("errors"):
                    st.caption(
                        "Some pages could not be checked: "
                        + "; ".join(result["errors"][:3])
                    )

                candidates = result.get("candidates", [])

                if candidates:
                    options = [
                        f"{c['email']} · {c['confidence_label']}"
                        for c in candidates
                    ]

                    selected_label = st.selectbox(
                        "Choose an address to save",
                        options,
                        key=f"candidate_{selected}",
                    )

                    chosen = candidates[options.index(selected_label)]

                    st.markdown(
                        f"**Evidence page:** "
                        f"[{chosen['source_url']}]({chosen['source_url']})"
                    )

                    st.caption(
                        f"Email domain: {email_domain(chosen['email'])}"
                    )

                    st.caption(
                        f"Classification: {chosen['confidence_label']} · "
                        f"DNS: {chosen['mx_status']}"
                    )

                    st.caption(chosen["mx_detail"])

                    st.warning(
                        "A public address and an MX record do not prove "
                        "that the named founder owns the mailbox. "
                        "Review the source before saving."
                    )

                    if st.button(
                        "Save selected contact + evidence",
                        key=f"save_contact_{selected}",
                    ):
                        if (
                            valid_email_syntax(chosen["email"])
                            and valid_source_url(chosen["source_url"])
                        ):
                            save_founder_contact(
                                item["founder"],
                                item["company"],
                                chosen["email"],
                                chosen["source_url"],
                                chosen["source_type"],
                                chosen["mx_status"],
                            )

                            st.success(
                                "Contact and source evidence saved to the CRM."
                            )
                            st.rerun()

                else:
                    st.info(
                        "No eligible email addresses were found on the "
                        "scanned pages. Do not infer an address."
                    )

    # Manual research is useful when the crawler finds no email.
    with st.expander("Save an email I found manually"):
        st.caption(
            "Use this only for an address you personally found on a "
            "public source page. Enter the exact page where it appears."
        )

        manual_email = st.text_input(
            "Public email address",
            key=f"manual_email_{selected}",
            placeholder="founder@company.com",
        )

        manual_source = st.text_input(
            "Public source page URL",
            key=f"manual_source_{selected}",
            placeholder="https://company.com/about",
        )

        if st.button(
            "Validate and save manual contact",
            key=f"manual_save_{selected}",
        ):
            if not valid_email_syntax(manual_email):
                st.error("The email address has invalid syntax.")

            elif not valid_source_url(manual_source):
                st.error("Enter a valid public source URL.")

            else:
                mx_status, mx_detail = check_mx(manual_email)

                save_founder_contact(
                    founder=item["founder"],
                    company=item["company"],
                    email=manual_email.strip().lower(),
                    source_url=manual_source.strip(),
                    source_type="Manually reviewed public source",
                    mx_status=mx_status,
                )

                st.success("Manually researched contact saved.")
                st.caption(
                    f"Email domain: {email_domain(manual_email)} · "
                    f"MX: {mx_status}"
                )
                st.caption(mx_detail)
                st.rerun()
            
# ------------------------------ Outreach CRM ------------------------------
elif st.session_state.page == "Outreach CRM":
    st.markdown(
        '<div class="section-kicker">Step 04 · Keep relationships organised</div>',
        unsafe_allow_html=True,
    )
    st.title("Outreach CRM")
    st.write("A lightweight activity log for research, drafts and test sends.")

    activities = load_outreach()
    contacts = load_founder_contacts()
    sent_tests = sum(
        1 for row in activities if row["status"] == "Test simulated"
    )

    a, b, c, d = st.columns(4)
    a.metric("Total activities", len(activities))
    b.metric(
        "Drafts",
        sum(1 for row in activities if row["status"] == "Draft ready"),
    )
    c.metric("Test simulations", sent_tests)
    d.metric("Public contacts", len(contacts))

    if activities:
        df = pd.DataFrame([dict(row) for row in activities])
        edited = st.data_editor(
            df,
            use_container_width=True,
            hide_index=True,
            disabled=[
                "id", "founder", "company", "email", "subject", "updated_at"
            ],
            column_config={
                "status": st.column_config.SelectboxColumn(
                    "Status",
                    options=[
                        "Researched", "Draft ready", "Test simulated",
                        "Contacted (external)", "Replied", "Follow-up",
                        "Closed", "Not interested",
                    ],
                ),
                "notes": st.column_config.TextColumn("Notes"),
            },
            key="crm_editor",
        )

        if st.button("Save CRM changes", type="primary"):
            update_outreach(edited.to_dict("records"))
            st.success("CRM updated.")
            st.rerun()

        st.download_button(
            "Export activity CSV",
            df.to_csv(index=False).encode("utf-8"),
            "proofr_outreach_activity.csv",
            "text/csv",
        )
    else:
        st.info(
            "No activities yet. Open a founder profile and save a draft "
            "or simulate a test send."
        )

    st.markdown("### Public contact evidence")
    if contacts:
        contact_df = pd.DataFrame([dict(row) for row in contacts])
        st.dataframe(contact_df, use_container_width=True, hide_index=True)
        st.download_button(
            "Export contact research CSV",
            contact_df.to_csv(index=False).encode("utf-8"),
            "proofr_contact_research.csv",
            "text/csv",
        )
    else:
        st.caption("No public contacts have been saved yet.")

    st.warning(
        "No real founder emails are sent. MX present means the domain accepts "
        "mail routing; it does not confirm an individual mailbox."
    )

st.markdown("---")
st.caption(
    f"Proofr Outreach · Built as an explainable prototype · "
    f"Local time: {datetime.now().strftime('%d %b %Y, %H:%M')} · "
    "No real founder emails sent"
)