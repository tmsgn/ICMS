# 0001: Stack and scope

Date: 2026-12-14

Decisions:
- Single FastAPI backend with one PostgreSQL database and clear module boundaries (not separate microservices).
- Modules are independent and linked only by the student ID. Each office imports its own Excel files.
- Staff-only accounts. Students use the existing BDU portal. Public read-only timetable by section.
- Cafeteria is check-in only.
- Demo hosting: Render (API + database) and Vercel (dashboard), with a full local fallback via Docker Compose. The solver may run locally.

Reason: three people, about three months, three separate offices. Simpler deployment and fewer moving parts.

Note: the RAD mentions an earlier stack (Node gateway). Update the RAD in Stage 6.
