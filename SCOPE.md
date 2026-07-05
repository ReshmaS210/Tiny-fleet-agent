# SCOPE.md — CEDX Tiny Agent Fleet

**Candidate:** [Your Name]  
**CASE_ID:** CEDX-DEMO *(replace with your live-assigned CASE_ID)*  
**Industry:** Staffing / Recruiting  
**Pipeline Tier:** Full (all 5 stages + all probes)

## Industry Selection

**Staffing / Recruiting** — as shown in the CEDX workflow diagrams:
- New Job Req → Source Candidates → Intake → Normalize → Recruiter Review → Offer → Onboarding → Archive & Compliance
- Work-request records represent: candidate onboarding packs, contract renewals, placement reviews, billing reports, and new intakes
- The "amount" field represents placement fees / contract values
- Approval roles (risk_officer, compliance, finance_controller) map directly to staffing compliance workflows

## Amendment Formula

```
H = sha256(CASE_ID).hexdigest()
R = ["risk_officer","legal_counsel","compliance","finance_controller"][int(H[0],16) % 4]
T = 10000 + (int(H[1:3],16) % 50) * 1000
```

For CASE_ID=CEDX-DEMO: **role=risk_officer, threshold=17000**

## Agent Roster

| Agent | Role | Can Call |
|-------|------|----------|
| Orchestrator | orchestrator | Worker, Verifier |
| Worker | worker | (none) |
| Verifier | verifier | (none) |

## Tracer Commit

This SCOPE.md was pushed during the live kickoff call as the authorship anchor.
