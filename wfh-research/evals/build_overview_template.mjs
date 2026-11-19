import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const outputPath = process.argv[2];
if (!outputPath) throw new Error("Pass the path for overview-template.xlsx");

const ink = "#19323A";
const teal = "#155C56";
const slate = "#53686F";
const mist = "#EDF4F3";
const white = "#FFFFFF";
const font = "PingFang SC";
const styles = {
  title: { color: ink, size: 22, bold: true },
  nav: { color: teal, fill: mist, bold: true, center: true },
  navHere: { color: white, fill: teal, bold: true, center: true },
  band: { color: teal, fill: mist, bold: true, bottom: "#D5E4E1" },
  label: { color: slate, fill: "#F3F6F6", bold: true },
  metricLabel: { color: slate, fill: "#F3F7F6", center: true, size: 10 },
  metric: { color: ink, fill: "#F3F7F6", center: true, size: 16, bold: true },
  metricDate: { color: ink, fill: "#F3F7F6", center: true, size: 14, date: true },
  action: { color: "#114640", fill: "#DCF0EB", size: 15, bold: true },
  question: { color: ink, fill: "#E7F3F0", size: 14, bold: true },
  alertAction: { color: "#813A2B", fill: "#FBECE5", size: 15, bold: true },
  attention: { color: "#854711", fill: "#FAEDD6", bold: true, center: true },
  verify: { color: "#3E5D70", fill: "#E7EFF4", bold: true, center: true },
  header: { color: ink, fill: "#DCE9E7", bold: true, center: true, bottom: "#B8CECA", right: "#CADDD9" },
  stage: { color: slate, fill: "#F1F5F5", bold: true, center: true },
  stageHere: { color: white, fill: teal, bold: true, center: true },
  body: { color: ink, fill: white },
  tableBody: { color: ink, fill: white, right: "#DDE7E5" },
  tableAlt: { color: ink, fill: "#F4F7F6", right: "#DDE7E5" },
  muted: { color: slate, fill: "#F1F5F5", center: true },
  done: { color: "#145C44", fill: "#DEF0E6", bold: true, center: true },
  active: { color: "#204E77", fill: "#E4EFF9", bold: true, center: true },
  waiting: { color: "#78480E", fill: "#FAEDCF", bold: true, center: true },
  blocked: { color: "#872F35", fill: "#F9E7E8", bold: true, center: true },
  dropped: { color: "#535D67", fill: "#EDF0F1", center: true },
  stepId: { color: teal, bold: true, center: true },
  jump: { color: teal, fill: "#E1EFEC", bold: true, center: true },
};

const workbook = Workbook.create();
const sheets = ["进度总览", "研究方案", "步骤与产出", "研究决定"].map((name) => {
  const sheet = workbook.worksheets.add(name);
  sheet.showGridLines = false;
  return sheet;
});

Object.entries(styles).forEach(([name, style], index) => {
  const cell = sheets[0].getRange(`A${index + 1}`);
  cell.values = [[name]];
  cell.format.font.name = font;
  cell.format.font.size = style.size ?? 11;
  cell.format.font.color = style.color;
  cell.format.font.bold = style.bold ?? false;
  cell.format.wrapText = true;
  cell.format.verticalAlignment = "center";
  cell.format.horizontalAlignment = style.center ? "center" : "left";
  if (style.fill) cell.format.fill = style.fill;
  const borders = {};
  for (const edge of ["bottom", "right"]) {
    if (style[edge]) borders[edge] = { style: "thin", color: style[edge] };
  }
  if (Object.keys(borders).length) cell.format.borders = borders;
  if (style.date) cell.setNumberFormat("yyyy-mm-dd");
});

workbook.recalculate();
const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save(outputPath);
