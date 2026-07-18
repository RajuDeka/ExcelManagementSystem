import fs from "node:fs/promises";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const outputDir = "outputs";
const outputPath = `${outputDir}/Personnel_Register_Grouped_Headers.xlsx`;

const records = [
  [1, "EX001", "Hav / Clerk", "Aarav Sharma", new Date(2014, 5, 12), new Date(1992, 1, 18), "9000000001", "Meera Sharma (Wife)", new Date(2018, 10, 25), "Part II 118/2018 dated 2018-11-30", new Date(1993, 6, 8), "9000000101", "Teacher; Retired; Homemaker; Student", "None reported", "Meera; Rakesh; Sunita; Kavya", "Ishaan Sharma", new Date(2020, 3, 14), "Part II 041/2020 dated 2020-04-20", "12 Example Road, New Delhi, Delhi - 110001"],
  [2, "EX002", "Nk / Driver", "Vikram Singh", new Date(2011, 8, 5), new Date(1989, 8, 2), "9000000002", "Priya Singh (Wife)", new Date(2015, 1, 16), "Part II 072/2015 dated 2015-02-01", new Date(1990, 4, 21), "9000000102", "Accountant; Farmer; Homemaker; Student", "Father: hypertension", "Priya; Mahesh; Lata; Aman", "Anaya Singh", new Date(2017, 10, 9), "Part II 156/2017 dated 2017-11-14", "45 Sample Nagar, Jaipur, Rajasthan - 302001"],
  [3, "EX003", "L/Nk / Technician", "Rohan Das", new Date(2016, 2, 21), new Date(1995, 11, 30), "9000000003", "Anjali Das (Wife)", new Date(2020, 0, 10), "Part II 009/2020 dated 2020-01-17", new Date(1996, 2, 15), "9000000103", "Nurse; Shopkeeper; Homemaker; Student", "None reported", "Anjali; Prakash; Nandini; Riya", "", null, "", "8 Demo Lane, Guwahati, Assam - 781001"],
];

const workbook = Workbook.create();
const sheet = workbook.worksheets.add("Personnel Register");
sheet.showGridLines = false;

sheet.getRange("A1:S1").merge();
sheet.getRange("A1").values = [["DETAILS OF JCOs/ORs - C COY"]];

for (const address of ["A3:A4", "B3:B4", "C3:C4", "D3:D4", "E3:E4", "F3:F4", "G3:G4", "S3:S4"]) {
  sheet.getRange(address).merge();
}
for (const address of ["H3:L3", "M3:O3", "P3:R3"]) {
  sheet.getRange(address).merge();
}

sheet.getRange("A3").values = [["S No"]];
sheet.getRange("B3").values = [["Army No"]];
sheet.getRange("C3").values = [["Rank / Trade"]];
sheet.getRange("D3").values = [["Name"]];
sheet.getRange("E3").values = [["Date of Enrolment"]];
sheet.getRange("F3").values = [["Date of Birth"]];
sheet.getRange("G3").values = [["Indl Mob No"]];
sheet.getRange("H3").values = [["Details of NOK"]];
sheet.getRange("M3").values = [["Family Details"]];
sheet.getRange("P3").values = [["Details of Children"]];
sheet.getRange("S3").values = [["Home Address"]];
sheet.getRange("H4:L4").values = [["Name with relationship", "Date of Marriage", "Marriage Part II Order No with date", "Date of birth", "Contact No"]];
sheet.getRange("M4:O4").values = [["Profession / Studies", "Illness", "Wife's, Father's, Mother's & Siblings' Names"]];
sheet.getRange("P4:R4").values = [["Name", "Date of Birth", "Part II Order No with date"]];
sheet.getRange("A5:S7").values = records;

sheet.getRange("A1:S1").format = {
  fill: "#1F4E78",
  font: { bold: true, color: "#FFFFFF", size: 15 },
  horizontalAlignment: "center",
  verticalAlignment: "center",
  borders: { preset: "outside", style: "medium", color: "#17365D" },
};
sheet.getRange("A3:S4").format = {
  fill: "#5B9BD5",
  font: { bold: true, color: "#FFFFFF" },
  horizontalAlignment: "center",
  verticalAlignment: "center",
  wrapText: true,
  borders: { preset: "all", style: "thin", color: "#D9E2F3" },
};
sheet.getRange("A5:S7").format = {
  verticalAlignment: "top",
  wrapText: true,
  borders: { preset: "all", style: "thin", color: "#D9E2F3" },
};
sheet.getRange("A5:A7").format.horizontalAlignment = "center";
sheet.getRange("E5:F7").format.numberFormat = "yyyy-mm-dd";
sheet.getRange("I5:I7").format.numberFormat = "yyyy-mm-dd";
sheet.getRange("K5:K7").format.numberFormat = "yyyy-mm-dd";
sheet.getRange("Q5:Q7").format.numberFormat = "yyyy-mm-dd";

sheet.getRange("A1:S1").format.rowHeight = 28;
sheet.getRange("A3:S3").format.rowHeight = 28;
sheet.getRange("A4:S4").format.rowHeight = 52;
sheet.getRange("A5:S7").format.rowHeight = 48;

const widths = [8, 13, 16, 22, 15, 15, 14, 27, 16, 31, 15, 14, 29, 22, 38, 20, 17, 30, 42];
for (let index = 0; index < widths.length; index += 1) {
  sheet.getRangeByIndexes(0, index, 7, 1).format.columnWidth = widths[index];
}
sheet.freezePanes.freezeRows(4);
sheet.freezePanes.freezeColumns(4);

await fs.mkdir(outputDir, { recursive: true });
const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save(outputPath);

const inspection = await workbook.inspect({
  kind: "table",
  range: "Personnel Register!A1:S7",
  include: "values,formulas",
  tableMaxRows: 7,
  tableMaxCols: 19,
});
console.log(inspection.ndjson);
const errors = await workbook.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A",
  options: { useRegex: true, maxResults: 20 },
  summary: "formula error scan",
});
console.log(errors.ndjson);
const preview = await workbook.render({ sheetName: "Personnel Register", range: "A1:S7", scale: 1, format: "png" });
await fs.writeFile(`${outputDir}/Personnel_Register_Grouped_Headers_preview.png`, new Uint8Array(await preview.arrayBuffer()));
