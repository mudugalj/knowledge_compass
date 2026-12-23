/** Append only missing judged runs. Leave prior evaluation rows and other tabs intact. */
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {readFileSync} from 'node:fs';
const [input, output, modules] = process.argv.slice(2);
const path = createRequire(import.meta.url).resolve('@oai/artifact-tool', {paths:[modules,process.cwd()]});
const {FileBlob, SpreadsheetFile} = await import(pathToFileURL(path));
const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(input));
const sheet = workbook.worksheets.getItem('Judge Scores');
const old = sheet.getUsedRange().values;
const known = new Set(old.map(row=>row[0]));
const rows = JSON.parse(readFileSync(0,'utf8')).filter(row=>{
  if(known.has(row[0]))return false;
  known.add(row[0]);
  return true;
});
if(rows.length){
  const dest=sheet.getRangeByIndexes(old.length,0,rows.length,11);
  dest.format.wrapText=true;
  dest.format.rowHeight=94;
  dest.format.verticalAlignment='center';
  for (const col of [0,1,2,3,4,9,10])sheet.getRangeByIndexes(old.length,col,rows.length,1).setNumberFormat('@');
  dest.values=rows.map(row=>row.map(v=>typeof v==='string' && /^[=+@-]/.test(v)?"'"+v:v));
  await (await SpreadsheetFile.exportXlsx(workbook)).save(output);
}
