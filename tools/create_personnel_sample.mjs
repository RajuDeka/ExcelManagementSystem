import fs from "node:fs/promises";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const outputDir = "outputs";
const outputPath = `${outputDir}/Personnel_Register_Sample.xlsx`;

const headers = [
  "S No",
  "Army No",
  "Rank / Trade",
  "Name",
  "Date of Enrolment",
  "Date of Birth",
  "Indl Mob No",
  "NOK Name with Relationship",
  "NOK Date of Marriage",
  "NOK Marriage Part II Order No with Date",
  "NOK Date of Birth",
  "NOK Contact No",
  "Wife's / Father's / Mother's / Siblings' Names",
  "Family Profession / Studies",
  "Family Illness",
  "Child 1 Name",
  "Child 1 Date of Birth",
  "Child 1 Part II Order No with Date",
  "Home Address",
];

const rows = [
  [1, "EX001", "Hav / Clerk", "Aarav Sharma", new Date(2014, 5, 12), new Date(1992, 1, 18), "9000000001", "Meera Sharma (Wife)", new Date(2018, 10, 25), "Part II 118/2018 dated 2018-11-30", new Date(1993, 6, 8), "9000000101", "Meera Sharma; Rakesh Sharma; Sunita Sharma; Kavya Sharma", "Teacher; Retired; Homemaker; Student", "None reported", "Ishaan Sharma", new Date(2020, 3, 14), "Part II 041/2020 dated 2020-04-20", "12 Example Road, New Delhi, Delhi - 110001"],
  [2, "EX002", "Nk / Driver", "Vikram Singh", new Date(2011, 8, 5), new Date(1989, 8, 2), "9000000002", "Priya Singh (Wife)", new Date(2015, 1, 16), "Part II 072/2015 dated 2015-02-01", new Date(1990, 4, 21), "9000000102", "Priya Singh; Mahesh Singh; Lata Singh; Aman Singh", "Accountant; Farmer; Homemaker; Student", "Father: hypertension", "Anaya Singh", new Date(2017, 10, 9), "Part II 156/2017 dated 2017-11-14", "45 Sample Nagar, Jaipur, Rajasthan - 302001"],
  [3, "EX003", "L/Nk / Technician", "Rohan Das", new Date(2016, 2, 21), new Date(1995, 11, 30), "9000000003", "Anjali Das (Wife)", new Date(2020, 0, 10), "Part II 009/2020 dated 2020-01-17", new Date(1996, 2, 15), "9000000103", "Anjali Das; Prakash Das; Nandini Das; Riya Das", "Nurse; Shopkeeper; Homemaker; Student", "None reported", "", null, "", "8 Demo Lane, Guwahati, Assam - 781001"],
  [4, "EX004", "Sep / GD", "Karan Patel", new Date(2018, 6, 2), new Date(1997, 4, 11), "9000000004", "Sonal Patel (Mother)", null, "Not applicable", new Date(1971, 8, 3), "9000000104", "Dinesh Patel; Sonal Patel; Nisha Patel", "Business owner; Homemaker; Student", "Mother: diabetes", "", null, "", "27 Test Colony, Ahmedabad, Gujarat - 380001"],
];

const workbook = Workbook.create();
const sheet = workbook.worksheets.add("Personnel Register");
sheet.showGridLines = false;

// The application uses row 1 as the header row, so no title rows precede it.
sheet.getRange("A1:S1").values = [headers];
sheet.getRange("A2:S5").values = rows;

sheet.getRange("A1:S1").format = {
  fill: "#5B9BD5",
  font: { bold: true, color: "#FFFFFF" },
  horizontalAlignment: "center",
  verticalAlignment: "center",
  wrapText: true,
  borders: { preset: "all", style: "thin", color: "#D9E2F3" },
};
sheet.getRange("A2:S5").format = {
  verticalAlignment: "top",
  wrapText: true,
  borders: { preset: "all", style: "thin", color: "#D9E2F3" },
};
sheet.getRange("A2:A5").format.horizontalAlignment = "center";
sheet.getRange("E2:F5").format.numberFormat = "yyyy-mm-dd";
sheet.getRange("I2:I5").format.numberFormat = "yyyy-mm-dd";
sheet.getRange("K2:K5").format.numberFormat = "yyyy-mm-dd";
sheet.getRange("Q2:Q5").format.numberFormat = "yyyy-mm-dd";

sheet.getRange("A1:S1").format.rowHeight = 54;
sheet.getRange("A2:S5").format.rowHeight = 42;

const widths = [8, 13, 16, 22, 15, 15, 14, 27, 16, 31, 15, 14, 40, 29, 22, 20, 17, 30, 42];
for (let index = 0; index < widths.length; index += 1) {
  sheet.getRangeByIndexes(0, index, 5, 1).format.columnWidth = widths[index];
}

sheet.freezePanes.freezeRows(1);
sheet.freezePanes.freezeColumns(4);
sheet.tables.add("A1:S5", true, "PersonnelRegisterTable");

await fs.mkdir(outputDir, { recursive: true });
const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save(outputPath);

const check = await workbook.inspect({
  kind: "table",
  range: "Personnel Register!A1:S5",
  include: "values,formulas",
  tableMaxRows: 5,
  tableMaxCols: 19,
});
console.log(check.ndjson);
const errors = await workbook.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A",
  options: { useRegex: true, maxResults: 20 },
  summary: "formula error scan",
});
console.log(errors.ndjson);
const preview = await workbook.render({
  sheetName: "Personnel Register",
  range: "A1:S5",
  scale: 1,
  format: "png",
});
await fs.writeFile(`${outputDir}/Personnel_Register_Sample_preview.png`, new Uint8Array(await preview.arrayBuffer()));
