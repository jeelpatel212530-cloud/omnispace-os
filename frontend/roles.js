/*
 * Who sees what. This is the only place where the screens decide by role; the server checks every
 * request itself. An element with data-may="book" is shown to people who may "book", and code asks may("book").
 *
 *   S student or member      T teacher            M facility manager      A the institution's admin
 *   I platform or on-premise administrator of the institution
 *   P the platform's own team, while the institution allows them to look       C ... and to change things too
 *   O the platform's own team, always        W the platform owner alone
 *
 * The admin can add single rights to a basic role or take them away (People and permissions, Extra roles). RIGHT says which
 * right a thing belongs to; the server sends what is different for this person in state.data.my_rights.
 */
const MAY = {
  // sections
  "tab-command": "STMAIP",
  "tab-qr": "STMAIP",
  "tab-scheduler": "STMAIP",
  "tab-year": "STMAIP",
  "tab-allocation": "MAIC",
  "tab-exams": "STMAIP",
  "tab-agent": "MAIP",
  "tab-wayfinding": "STMAIP",
  "tab-assets": "STMAIP",
  "tab-attendance": "STMAI", // and only for whom it holds something, see may()
  "tab-ai": "STMAIP",
  "tab-vertical-ops": "TMAIP",
  "tab-spatial-stage5": "STMAIP",
  "tab-building-plans": "AC",
  "tab-architect": "A", // where pipes, cables and cameras run: never for the platform's own team
  "tab-foresight": "MA",
  "tab-tasks": "MA",
  "tab-branches": "STMAIP", // in the menu only where there are several, see applyRoles()
  "tab-org-vault": "STMAP",
  "tab-governance": "AIO",
  "tab-telemetry": "MAIP",
  "tab-devops": "MAIPO",

  // rooms
  useRoom: "TMAI", // check in, take a free room, finish early
  scanCheckIn: "STMAI", // with the code on the door also a student
  reportFault: "STMAIC",
  closeRoom: "MAIC",
  closeWing: "MAIC",
  findEmpty: "MAIC",
  doorCodes: "AIP",
  doorTablet: "MAI",
  guestCode: "MAI",
  news: "TMAIP",

  // timetable
  book: "TMAIC",
  moveOthers: "AIC",
  cancelAny: "MAIC",
  importCalendar: "TMAIC",
  importCsv: "MAIC",
  subjectColour: "TMAIC", // the colour of a subject in the timetable
  daysOff: "MAIC", // holidays and vacations
  teacherNames: "MAI", // who teaches under which name: never for the platform's own team, also not while it may change things
  planExams: "MAIC", // published exams are for everybody
  giveRooms: "MAIC", // rooms for many classes at once
  approvePlans: "AIC",
  connectData: "A",

  // buildings
  editCampus: "AC",
  editInside: "AC", // how buildings look in 3D and what happens in them
  addRoomOnly: "MI", // may add a room, but not change buildings
  buildingMode: "MAIC",
  campusLists: "STMAP",

  // repairs and visitors
  repairs: "MAIC",
  acknowledge: "MAI",
  addUse: "MAIC",
  editEquipment: "MA",
  walkingTimes: "MA",
  agent: "MAI", // decide what the operations agent does; the platform team may only look
  shifts: "MAIP",
  editShifts: "MA",
  askPass: "TMAI",
  approvePass: "MA",
  revokePass: "MA",
  gate: "MAI", // check visitors in and out, gates and parking

  // attendance. The platform's own team is never in here, whatever an institution allows
  myAttendance: "S",
  takeAttendance: "TAI",
  attendanceReports: "TAI",
  studentLists: "AI",
  staffHere: "TMA",
  staffList: "MAI",
  manageAttendance: "AI",

  // assistant and energy
  chat: "STMAIC",
  voice: "STMAIC", // not for visitors of a branch: they ask in writing
  documents: "STMAIC",
  energy: "MAIP",
  switchEnergy: "MAI",
  recordSavings: "MA",
  advice: "MAIC",
  emergency: "MAIP",
  voiceSettings: "MAI",

  // institution
  editProfile: "A",
  addBranches: "A",
  addMaterial: "TMA", addDocuments: "TMA",
  removeMaterial: "A",
  editStages: "A",
  myFiles: "STMA",
  people: "A", // everything about them, also extra roles and the access of the platform team
  peopleList: "A", // who is there, inviting and removing
  makeRoles: "A", // own roles for the people in their charge, see backend/in_charge.py
  adminPrivacy: "I",

  // records and settings
  sensors: "MAI",
  sensorKeys: "A",
  settings: "AI",
  partsAndPlan: "A",
  institutionType: "A",
  olderRecords: "MAIP",
  keepDays: "AI",
  messages: "MAIP",
  editMessages: "MAI",
  vault: "MAP",
  auditTrail: "AIP",
  editVault: "A",
  spotCheck: "MAI",
  report: "MAIP",
  buildingModel: "A",

  // the platform itself
  platform: "O",
  platformOwner: "W",
};

const RIGHT = {
  book: "book_rooms", moveOthers: "move_classes", cancelAny: "manage_timetable", importCalendar: "manage_timetable", importCsv: "manage_timetable", subjectColour: "manage_timetable", teacherNames: "manage_timetable", daysOff: "manage_timetable", planExams: "manage_timetable",
  giveRooms: "manage_timetable", approvePlans: "approve_plans",
  reportFault: "report_faults", closeRoom: "manage_repairs", repairs: "manage_repairs", acknowledge: "manage_repairs", addUse: "manage_repairs", editEquipment: "manage_repairs",
  shifts: "manage_repairs", editShifts: "manage_repairs", editCampus: "manage_rooms", editInside: "decorate_buildings", "tab-building-plans": "manage_rooms", "tab-architect": "manage_rooms", addRoomOnly: "manage_rooms", buildingMode: "manage_rooms", closeWing: "manage_rooms",
  walkingTimes: "manage_rooms", askPass: "ask_visitors", approvePass: "manage_visitors", revokePass: "manage_visitors", gate: "manage_visitors", takeAttendance: "take_attendance",
  attendanceReports: "see_attendance", studentLists: "student_lists", peopleList: "manage_people", makeRoles: "make_roles", report: "see_reports", spotCheck: "see_reports", olderRecords: "see_reports",
  findEmpty: "see_reports", "tab-foresight": "see_reports", "tab-tasks": "manage_timetable", advice: "see_reports", addMaterial: "add_material", addDocuments: "add_material", chat: "use_assistant", voice: "use_assistant", documents: "use_assistant",
};
const OPENS = { // a section is there for whom it holds something
  "tab-allocation": ["giveRooms", "approvePlans"],
  "tab-attendance": ["manageAttendance", "myAttendance", "takeAttendance", "attendanceReports", "studentLists", "staffHere", "staffList"],
  "tab-ai": ["chat", "energy"],
  "tab-vertical-ops": ["askPass", "approvePass", "shifts"],
  "tab-governance": ["peopleList", "makeRoles", "adminPrivacy", "platform"],
  "tab-devops": ["partsAndPlan", "olderRecords", "auditTrail", "report", "settings", "messages", "vault", "platform"],
};

const ROLE_LETTER = {
  STANDARD_USER: "S", INSTRUCTOR: "T", FACILITY_MANAGER: "M", CENTRAL_ADMIN: "A", PLATFORM_ADMIN: "I", ON_PREM_ADMIN: "I",
};
const PLATFORM_ROLES = ["MASTER_OWNER", "MASTER_ADMIN"];
const isPlatformRole = (role) => PLATFORM_ROLES.includes(role);

/** The letters of the person using the page now. */
function myLetters() {
  if (!isPlatformRole(state.role)) return ROLE_LETTER[state.role] || "";
  const access = state.access || {};
  return "O" + (state.role === "MASTER_OWNER" ? "W" : "")
    + (access.status === "OPEN" ? (access.can_change ? "PC" : "P") : "")
    + (access.status === "SAMPLE" ? "I" : ""); // the demo institutions, which have no people of their own
}

const NOT_IN_DEMO = ["editMessages"]; // the server keeps the platform team out of these everywhere
const WHEN_SWITCHED_ON = { myAttendance: "students", takeAttendance: "students", attendanceReports: "students", studentLists: "students", staffHere: "staff", staffList: "staff" }; // attendance is off to begin with

const PART_OF = { chat: "assistant", voice: "assistant", documents: "documents", addDocuments: "documents", askPass: "visitors", approvePass: "visitors", revokePass: "visitors", gate: "visitors" }; // backend/institution_parts.py
/** A section that this type of institution does not use, or that is switched off for this one. */
const isClosed = (tab) => state.hiddenTabs.includes(tab) || (state.data?.closed_tabs || []).includes(tab);

/** What somebody of another branch finds in this one: they look around, and change nothing (backend/branches.py). */
const VISITORS = ["tab-branches", "tab-command", "tab-scheduler", "tab-wayfinding", "tab-spatial-stage5", "tab-ai", "chat"];

function may(what) {
  if (state.data?.branch?.visiting && !VISITORS.includes(what)) return false;
  if (what === "addBranches" && state.data?.branch?.several) return false; // then it is on the page Branches
  if ((state.data?.parts_off || []).includes(PART_OF[what])) return false;
  if (isPlatformRole(state.role) && NOT_IN_DEMO.includes(what)) return false;
  if (WHEN_SWITCHED_ON[what] && !state.data?.attendance?.[WHEN_SWITCHED_ON[what]]) return false;
  if (OPENS[what]) return OPENS[what].some(may);
  const mine = state.data?.my_rights?.[RIGHT[what]];
  if (what === "book" && state.data?.my_rights?.move_classes) return true; // an exam is booked with the same form
  if (mine !== undefined) return mine;
  return [...myLetters()].some((letter) => (MAY[what] || "").includes(letter));
}

/** Show or hide everything marked with data-may, and the sections of the menu. */
function applyRoles() {
  document.querySelectorAll("[data-may]").forEach((el) => el.classList.toggle("hidden", !el.dataset.may.split(" ").some(may)));
  document.querySelectorAll("#phaseTabs .tab").forEach((tab) => {
    tab.classList.toggle("hidden", !may(tab.dataset.tab) || isClosed(tab.dataset.tab) || (tab.dataset.tab === "tab-branches" && !state.data?.branch?.several));
  });
  const names = { // a section is called after what this person finds in it
    "tab-scheduler": may("book") ? "Timetable and booking" : "Timetable and free rooms",
    "tab-ai": may("energy") ? "Assistant and energy" : "Assistant",
    "tab-vertical-ops": !may("shifts") ? "Visitors" : may("askPass") || may("approvePass") ? "Visitors and shifts" : "Shifts",
    "tab-governance": isPlatformRole(state.role) ? "Institutions" : "People and permissions",
  };
  for (const [id, name] of Object.entries(names)) {
    document.querySelector(`#phaseTabs [data-tab="${id}"]`).textContent = name;
    $(id).querySelector("h2").textContent = name;
  }
  document.querySelectorAll("#phaseTabs .nav-group").forEach((group) => {
    group.classList.toggle("hidden", !group.querySelector(".tab:not(.hidden)"));
  });
}
