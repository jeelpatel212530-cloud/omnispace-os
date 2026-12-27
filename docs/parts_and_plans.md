# Parts, plans and an institution's own look

**Parts.** Ten parts can be switched off for one institution: Exams, Rooms for classes, Plan a building, Attendance, Look ahead, Tasks and approvals, Operations
agent, Assistant, Documents, Visitors. The admin does it under *Records and settings > Parts and plan*. The part disappears from the menu, the server refuses its
addresses, regular jobs leave it out, and neither the assistant nor a task reaches it. Nothing is deleted. Rooms, bookings, repairs, people and settings are the core and cannot be switched off.

**Plans.** The platform owner sets a plan under *Institutions > Plan and limits*: a name, an end, which parts belong to it, and limits on buildings, rooms, people,
documents and questions a day to AI services outside. The admin sees the plan and how much of it is used. The platform owner sees only the plan.

- A limit is checked when a change is saved, whatever way it came about: by hand, from a file, from a drawn building. If it would be too many, nothing of that change is saved.
- If there are already more than the limit allows, all of them stay and can be changed. Only new ones are refused.
- When a plan has ended, the admin is told. Nothing is switched off: a campus must not stand still because of an invoice. There is no payment in OmniSpace.

**Look.** The admin chooses a logo (PNG, JPEG or WebP, 60 KB at most) and the colour of the buttons under *Our institution*. A colour on which white writing is hard to
read is refused. SVG is refused because it can hold a program.

For developers: `backend/institution_parts.py`. A new part is one line in `PARTS`; if it is a section of the menu, its addresses and its tab stand there and nowhere else.
