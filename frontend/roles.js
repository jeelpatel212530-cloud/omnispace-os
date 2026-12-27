/*
 * Who sees what. This is the only place where the screens decide by role; the server checks every
 * request itself. An element with data-may="book" is shown to people who may "book", and code asks may("book").
 *
 *   S student or member      T teacher            M facility manager      A the institution's admin
 *   I platform or on-premise administrator of the institution
 *   P the platform's own team, while the institution allows them to look       C ... and to change things too
 *   O the platform's own team, always        W the platform owner alone
 */
const MAY = {
  // sections
  "tab-command": "STMAIP",
  "tab-qr": "STMAIP",
  "tab-scheduler": "STMAIP",
  "tab-wayfinding": "STMAIP",
  "tab-assets": "STMAIP",
  "tab-attendance": "STMAI", // and only for whom it holds something, see may()
  "tab-ai": "STMAIP",
  "tab-vertical-ops": "TMAIP",
  "tab-spatial-stage5": "STMAIP",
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
  daysOff: "MAIC", // holidays and vacations
  connectData: "A",

  // buildings
  editCampus: "AC",
  addRoomOnly: "MI", // may add a room, but not change buildings
  buildingMode: "MAIC",
  campusLists: "STMAP",

  // repairs and visitors
  repairs: "MAIC",
  acknowledge: "MAI",
  addUse: "MAIC",
  editEquipment: "MA",
  walkingTimes: "MA",
  shifts: "MAIP",
  editShifts: "MA",
  askPass: "TMAI",
  approvePass: "MA",
  revokePass: "MA",
  gate: "MAI", // check visitors in and out, gates and parking

  // attendance. The platform's own team is never in here, whatever an institution allows
  myAttendance: "S",
  takeAttendance: "TAI",
  staffHere: "TMA",
  staffList: "MAI",
  manageAttendance: "AI",

  // assistant and energy
  chat: "STMAIC",
  energy: "MAIP",
  switchEnergy: "MAI",
  recordSavings: "MA",
  advice: "MAIC",
  emergency: "MAIP",
  voiceSettings: "MAI",

  // institution
  editProfile: "A",
  addMaterial: "TMA",
  removeMaterial: "A",
  editStages: "A",
  myFiles: "STMA",
  people: "A",
  adminPrivacy: "I",

  // records and settings
  sensors: "MAI",
  sensorKeys: "A",
  settings: "AI",
  institutionType: "A",
  olderRecords: "MAIP",
  keepDays: "AI",
  messages: "MAIP",
  editMessages: "MAI",
  vault: "MAP",
  editVault: "A",
  spotCheck: "MAI",
  report: "MAIP",
  buildingModel: "A",

  // the platform itself
  platform: "O",
  platformOwner: "W",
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
const WHEN_SWITCHED_ON = { myAttendance: "students", takeAttendance: "students", staffHere: "staff", staffList: "staff" }; // attendance is off to begin with

function may(what) {
  if (isPlatformRole(state.role) && NOT_IN_DEMO.includes(what)) return false;
  if (WHEN_SWITCHED_ON[what] && !state.data?.attendance?.[WHEN_SWITCHED_ON[what]]) return false;
  if (what === "tab-attendance") return may("manageAttendance") || Object.keys(WHEN_SWITCHED_ON).some(may);
  return [...myLetters()].some((letter) => (MAY[what] || "").includes(letter));
}

/** Show or hide everything marked with data-may, and the sections of the menu. */
function applyRoles() {
  document.querySelectorAll("[data-may]").forEach((el) => el.classList.toggle("hidden", !el.dataset.may.split(" ").some(may)));
  document.querySelectorAll("#phaseTabs .tab").forEach((tab) => {
    tab.classList.toggle("hidden", !may(tab.dataset.tab) || state.hiddenTabs.includes(tab.dataset.tab));
  });
  const names = { // a section is called after what this person finds in it
    "tab-scheduler": may("book") ? "Timetable and booking" : "Timetable and free rooms",
    "tab-ai": may("energy") ? "Assistant and energy" : "Assistant",
    "tab-vertical-ops": may("shifts") ? "Visitors and shifts" : "Visitors",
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
