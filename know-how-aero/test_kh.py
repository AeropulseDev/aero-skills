import contextlib, io, tempfile, unittest
from pathlib import Path
import kh

NOTE = ('---\ntitle: Оплата API\nurl: https://example.test/price\ntags: [оплата, 402]\nfetched: 2026-12-10\n---\n\n'
        '# Оплата API\n\nДата проверки: 2026-12-10.\n\n## Суть\n\n'
        'Счёт выставляет менеджер сервисного центра, менеджер звонит в `GetInvoice`.\n\n'
        '## Источники\n\n- https://example.test/price\n')

class KhTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.root = Path(self.td.name)
        folder = self.root/'diadok'; (folder/'sources').mkdir(parents=True)
        (folder/'_folder.md').write_text('---\ntitle: Диадок\nfetched: 2026-12-10\ntags: [диадок, контур]\n---\n\nПапка темы `diadok`.\n', encoding='utf-8')
        (folder/'2026-12-10_note.md').write_text(NOTE, encoding='utf-8')
        (folder/'sources'/'_folder.md').write_text('---\ntitle: Выдержки\nfetched: 2026-12-10\ntags: [дословно]\n---\n', encoding='utf-8')
        (folder/'sources'/'site.md').write_text('---\ntitle: Сайт\nfetched: 2026-12-10\ntags: [сайт]\n---\n\n# Сайт\n\n## Цитата\n\nТекст выдержки.\n', encoding='utf-8')
        for name in ('README.md', 'INDEX.md'): (self.root/name).write_text('служебный файл\n', encoding='utf-8')
        (self.root/'other').mkdir(); (self.root/'other'/'diadok-2026-12-10.md').write_text(NOTE, encoding='utf-8')

    def tearDown(self): self.td.cleanup()

    def run_kh(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = kh.main(['--root', str(self.root), *argv])
        return code, out.getvalue()

    def test_folder_tags_are_inherited_by_nested_notes_only(self):
        docs, folders = kh.scan(self.root)
        by_rel = {doc['rel']: doc['tags'] for doc in docs}
        self.assertEqual(by_rel['diadok/2026-12-10_note.md'], ['оплата', '402', 'диадок', 'контур'])
        self.assertEqual(by_rel['diadok/sources/site.md'], ['сайт', 'диадок', 'контур', 'дословно'])   # теги папок — от внешней к вложенной
        self.assertEqual(by_rel['other/diadok-2026-12-10.md'], ['оплата', '402'])
        self.assertEqual({folder['rel']: folder['tags'] for folder in folders}['diadok/_folder.md'], ['диадок', 'контур'])
        self.assertEqual([doc['rel'] for doc in docs], ['diadok/2026-12-10_note.md', 'diadok/sources/site.md', 'other/diadok-2026-12-10.md'])

    def test_find_splits_phrase_and_searches_tags(self):
        code, out = self.run_kh('find', 'сервисного центра')
        self.assertEqual(code, 0); self.assertIn('нашлось: заметок 2', out.lower())   # обе заметки с одинаковым текстом
        code, out = self.run_kh('find', 'контур qdrant')
        self.assertEqual((code, out), (1, 'В know_how не нашлось: контур qdrant — искать в сети, результат сохранить (kh.py new).\n'))
        code, out = self.run_kh('find', 'контур, дословно', '-n', '1')
        self.assertEqual(code, 0); self.assertIn('diadok/sources/site.md', out); self.assertNotIn('diadok/2026-12-10_note.md', out)
        code, out = self.run_kh('find', ' , ')
        self.assertEqual(code, 1); self.assertIn('Нет слов', out)

    def test_check_reports_missing_inheritance(self):
        docs, folders = kh.scan(self.root)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(kh.check(docs, folders), 0)
        self.assertIn('теги папок наследуются', out.getvalue())
        docs[0]['tags'] = list(docs[0]['own'])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(kh.check(docs, folders), 1)
        self.assertEqual(out.getvalue().count('теги папок не дошли'), 1)
        folders[0]['own'] = []; folders[0]['tags'] = []
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(kh.check(docs, folders), 1)   # пустая папка тегов — сама по себе проблема
        self.assertIn('папка без тегов', out.getvalue())

    def test_index_lists_tags_and_keywords_stably(self):
        docs, folders = kh.scan(self.root)
        with contextlib.redirect_stdout(io.StringIO()):
            kh.build_index(self.root, docs, folders); first = (self.root/'INDEX.md').read_text(encoding='utf-8')
            kh.build_index(self.root, docs, folders); second = (self.root/'INDEX.md').read_text(encoding='utf-8')
        self.assertEqual(first.splitlines()[2:], second.splitlines()[2:])  # время сборки — в третьей строке
        self.assertIn('теги: оплата, 402, диадок, контур', first)
        self.assertIn('`контур` (2)', first)
        self.assertNotIn('⚑ нет', first)
        self.assertIn('ключевые слова: example.test, getinvoice, менеджер', first)   # сайт и идентификатор (равный вес — по алфавиту), слово от двух вхождений
        self.assertIn('ключевые слова: цитата', first)                               # слово заголовка; тег «сайт» не повторяется
        self.assertNotIn('README', first)


if __name__=='__main__': unittest.main()
