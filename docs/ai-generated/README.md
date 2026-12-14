# FlowMind design drafts

AI-generated project notes and design artefacts belong under this directory. Group drafts by purpose and module. Keep reviewed black-book material under `docs/report/` when it is prepared.

## Module 1 review

Open [the two-screen wireframe](design/module-01/wireframes.html) in a browser. The screens show a sample submission and an employee's sample queue. Labels and queue order are illustrative. Assignment belongs to Module 3. Personal completion trends belong to Module 4.

Walk through the two account-access requests. Ask the reviewer which one should be handled first and which detail in the description explains the decision. Record any changes to the tier definitions before preparing training examples.

## Planned implementation layout

Create these directories as their first real files are added.

| Path | Responsibility |
| --- | --- |
| `apps/web/` | Employee portal and supervisor dashboard |
| `apps/api/` | FastAPI endpoints, authentication, task storage and assignment logic |
| `ml/` | Dataset generation, classifier and duration-model training and evaluation |
| `workflows/n8n/` | Versioned automation workflow definitions |
| `infra/` | Local deployment configuration |
| `docs/report/` | Reviewed project report material |
