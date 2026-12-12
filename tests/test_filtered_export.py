import csv
import io
import json
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node.js is needed to test the HTML viewer")
class FilteredExportTests(unittest.TestCase):
    def test_csv_uses_all_matching_rows_and_omits_private_fields(self):
        template = (Path(__file__).resolve().parents[1] / "dashboard.html").read_text(encoding="utf-8")
        functions = []
        for name in ("matchingTableRowIds", "filteredUrlSummaryCSV", "reportCSV", "indexUrlSources",
                     "matchesUrlSource", "maskedTableSizes", "sharedSummaryCSV", "inventoryCounts"):
            start = template.index("function " + name + "(")
            functions.append(template[start:template.index("\n}", start) + 2])
        # Include the viewer's actual evidence labels and label function.
        evidence = template[template.index("const coverageLabels="):template.index("function collectionSummary(")]
        script = "\n".join([evidence, *functions]) + """
        const run={executionOptions:{mode:'collect'}}, collator=new Intl.Collator('ko',{numeric:true});
        let view='urls', query='', filter='', assetHost='', urlEvidenceFilter='', urlFunction='', urlSource='';
        let sortedTable=null, matchedTable=null, readerFilter='';
        let urlPrioritySort='name-asc', includeExcludedUrls=false;
        const rows=Array.from({length:35},(_,i)=>[
          'https://person:secret@docs.example.test/guide/'+i+'?token=private#anchor',
          'docs.example.test','200','문서','GAU']);
        rows.push(['https://docs.example.test/guide/not-probed','docs.example.test','NotProbed','문서','GAU'],
          ['https://api.example.test/other','api.example.test','404','API','Katana'],
          ['/bad?private','private','private-status'],
          ['https://=formula.example.test/path','=formula.example.test','200']);
        const sourceIndexes=new WeakMap();
        rows[0][4]='GAU, Waybackurls, GAU';
        rows[1][4]='GAU, GAU';
        rows[2][4]="'-";
        const table={rows,filter:2,sourceIndex:indexUrlSources(rows)};
        assetHost='docs.example.test';urlFunction='문서';filter='200';
        const docs=filteredUrlSummaryCSV(table.rows,matchingTableRowIds());
        assetHost='';urlFunction='';filter='';
        const all=filteredUrlSummaryCSV(table.rows,matchingTableRowIds());
        const masked=filteredUrlSummaryCSV(table.rows,matchingTableRowIds(),true);
        const sizes=maskedTableSizes([{title:'private',headers:['person','secret'],rows:[['private','secret']]}]);
        run.urls=rows;run.scope=['private'];run.note='secret';
        const summary=sharedSummaryCSV();
        urlSource='multiple';
        const overlap=matchingTableRowIds();
        urlSource='name:Waybackurls';
        const byName=matchingTableRowIds();
        urlSource='missing';
        const unknown=matchingTableRowIds().slice().sort((a,b)=>a-b);
        console.log(JSON.stringify([docs,all,overlap,byName,unknown,Object.fromEntries(table.sourceIndex.counts),
                                    masked,sizes,summary]));
        """
        completed = subprocess.run([shutil.which("node"), "-e", script], check=True,
                                   capture_output=True, text=True, timeout=10)
        filtered, all_rows, overlap, by_name, unknown, counts, masked, sizes, summary = json.loads(completed.stdout)
        self.assertEqual(overlap, [0])
        self.assertEqual(by_name, [0])
        self.assertEqual(unknown, [2, 37, 38])
        self.assertEqual(counts["GAU"], {"total": 35, "only": 34})
        self.assertEqual(counts["Waybackurls"], {"total": 1, "only": 0})
        self.assertTrue(filtered.startswith("\ufeff"))
        parse = lambda text: list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
        self.assertEqual(parse(filtered), [["호스트", "HTTP 상태 또는 확인 근거", "URL 수"],
                                          ["docs.example.test", "200", "35"]])
        self.assertIn(["docs.example.test", "요청 생략 · 공개 기록 수집", "1"], parse(all_rows))
        self.assertIn(["api.example.test", "404", "1"], parse(all_rows))
        self.assertIn(["'=formula.example.test", "200", "1"], parse(all_rows))
        self.assertIn(["호스트 미확인", "기타 · 사유 미확인", "1"], parse(all_rows))
        for fragment in ("/guide/", "private", "person", "secret", "#anchor", "GAU"):
            self.assertNotIn(fragment, all_rows)
        self.assertEqual(json.loads(sizes), [{"table": 1, "rows": 1, "columns": 2}])
        for output in (masked, summary):
            for fragment in ("example.test", "private", "person", "secret", "GAU", "#anchor"):
                self.assertNotIn(fragment, output)
        self.assertEqual(sum(int(row[2]) for row in parse(masked)[1:]), 39)
        self.assertIn(["고유 URL", "39"], parse(summary))
