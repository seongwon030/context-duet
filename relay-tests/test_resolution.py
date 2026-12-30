import unittest
import test_duet_merge as base
import duet_merge as merge

class Review(unittest.TestCase):
    setUp = base.DuetMerge.setUp
    git = base.DuetMerge.git
    scan = base.DuetMerge.scan
    publish = base.DuetMerge.publish
    undo = base.DuetMerge.undo

    def test_hunks_retain_shared_lines_and_reject_stale(self):
        self.a.write_text('X\ntwo\nA\n')
        self.b.write_text('Y\ntwo\nB\n')
        row, = self.scan()['files']
        self.assertEqual(len(row['hunks']),2)
        for values in [[],['codex'],['codex',{'text':'password=example'}]]:
            with self.assertRaises(ValueError):
                self.publish(**{'home.txt':{'hunks':values}})
        self.publish(**{'home.txt':{'hunks':['codex',{'text':'reviewed\n'}]}})
        self.assertEqual(self.file.read_text(),'X\ntwo\nreviewed\n')
        self.undo()

    def test_move_and_edit(self):
        self.a.rename(self.a.parent/'moved.txt')
        self.b.write_text('edited')
        self.publish()
        self.assertFalse(self.file.exists())
        self.assertEqual((self.root/'moved.txt').read_text(),'edited')
        self.undo()
        self.assertEqual(self.file.read_text(),'one\ntwo\nthree\n')

    def test_asset_undo_and_ambiguous_assets(self):
        p=self.a.parent/'logo.png'
        p.write_bytes(b'\x89PNG\r\n\x1a\n\x00abc')
        self.assertNotIn('abc',str(self.scan()['files']))
        self.publish()
        self.assertEqual((self.root/p.name).read_bytes(),p.read_bytes())
        self.undo()
        (self.b.parent/p.name).write_bytes(p.read_bytes()+b'z')
        self.assertTrue(self.scan()['files'][0]['conflict'])

    def test_existing_unrelated_dirty(self):
        (self.root/'personal.txt').write_text('keep')
        self.a.write_text('worker')
        self.publish()
        self.undo()
        self.assertEqual((self.root/'personal.txt').read_text(),'keep')

    def test_partial_recovery(self):
        self.a.write_text('first')
        self.b.write_text('second')
        (self.a.parent/'guide.md').write_text('## Hi')
        def publish(partial,choices):
            scan=merge.scan(self.root,self.base,self.trees,folder=self.folder)
            return merge.merge(self.root,self.base,self.trees,self.folder,scan['revision'],choices,partial=partial)
        publish(True,{})
        self.assertEqual((self.root/'guide.md').read_text(),'## Hi')
        self.assertEqual(self.file.read_text(),'one\ntwo\nthree\n')
        (self.root/'guide.md').write_text('user')
        with self.assertRaises(ValueError):publish(False,{'home.txt':'claude'})
        (self.root/'guide.md').write_text('## Hi')
        publish(False,{'home.txt':'claude'})
        self.assertEqual(self.file.read_text(),'second')
        self.undo()
        self.assertFalse((self.root/'guide.md').exists())
        self.assertEqual(self.file.read_text(),'one\ntwo\nthree\n')

    def test_web_paths(self):
        for f in ['app/[id]/page.tsx','app/@modal/page.tsx','src/design/tokens.ts','src/PasswordInput.tsx']:
            path=self.a.parent/f
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_text('export const active = true')
        self.assertEqual(len(self.scan()['files']),4)
        for f in ['.env.local','secret.key','token.json','password.txt','access-token.ts']:
            self.assertFalse(merge.backups.eligible(self.root,f))

    def test_clean_git_merge_cannot_hide_css_collision(self):
        value = b'.pay {\n  color: blue;\n  display: block;\n}\n'
        a = value.replace(b'  color:',b'  padding: 1px;\n  color:')
        b = value.replace(b'}',b'  padding: 2px;\n}')
        self.assertTrue(merge._combine("checkout.css",value,a,b,False)[1])

    def test_rejected_candidate_goes_to_review(self):
        path = self.root/'card.css'
        path.write_text('.card { padding: 12px; }')
        self.git('add','card.css')
        self.git('commit','-qm','base css')
        self.base=self.git('rev-parse','HEAD').decode().strip()
        for tree in self.trees.values():
            base.subprocess.check_call(['git','switch','--quiet','--detach',self.base],cwd=tree)
        (self.a.parent/'card.css').write_text('.card { padding: 12px; color: red; }')
        (self.b.parent/'card.css').write_text('.card { padding: 12px; display: flex; }')
        initial=self.scan()
        self.assertTrue(initial['files'][0]['composed'])
        review=merge.scan(self.root,self.base,self.trees,rejected=initial['revision'])
        self.assertTrue(review['files'][0]['conflict'])

    def test_no_deletes_during_partial(self):
        self.a.unlink()
        (self.a.parent/'price.ts').write_text('left')
        (self.b.parent/'price.ts').write_text('right')
        self.assertEqual(self.scan()['independent'],[])

    def test_independent_module_with_verification(self):
        from reconcile import independent
        rows = {'src/cart.ts':(b'x',b'a',b'b',420),
                'src/banner.ts':(None,b'export const heading = "Hello"',None,420),
                'src/caller.ts':(None,b'import {x} from "./cart"',None,420),
                'guide.md':(None,b'api.md',None,420),
                'api.md':(None,b'cart.ts',None,420)}
        self.assertEqual(independent(rows,{'src/cart.ts'},verified=True),{'src/banner.ts'})
        self.assertEqual(independent(rows,{'src/cart.ts'}),set())

    def test_separated_duplicate_props_go_to_review(self):
        before = b'export const X = <Widget\n name="a"\n value={1}\n/>'
        left = before.replace(b' name=',b' ok={true}\n name=')
        right = before.replace(b'/>',b' ok={false}\n/>')
        self.assertTrue(merge._combine('card.jsx',before,left,right,True)[1])
