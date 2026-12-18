import tempfile, subprocess, unittest, json
from pathlib import Path
from git_capture import *
from test_wr60 import vrow,crow,raw,alert,T
def cmd(repo,*a):
    return subprocess.check_output(['git','-C',str(repo),*a],stderr=subprocess.DEVNULL)
def mkrepo(root,files):
    root.mkdir();cmd(root,'init','-q');cmd(root,'config','user.name','WR60 Test')
    cmd(root,'config','user.email','wr60@example.invalid')
    for rel,data in files.items():
        p=root/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
    cmd(root,'add','.');cmd(root,'commit','-qm','test fixture')
    return cmd(root,'rev-parse','HEAD').decode().strip()
class Adapter(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.p=self.root/'public';self.q=self.root/'private'
        now=utc_now();now=now-now%60000
        self.rv=raw([vrow(now)]);self.rc=raw([crow(now,spot=-.1)])
        b=json.dumps({str(now-60000):[100,100,100]}).encode()
        self.pc=mkrepo(self.p,{PATHS['v1'][1]:self.rv})
        self.qc=mkrepo(self.q,{PATHS['cg2'][1]:self.rc,PATHS['alert'][1]:alert(now),PATHS['base'][1]:b,PATHS['fast'][1]:b})
    def tearDown(self):self.tmp.cleanup()
    def test_authentic_bytes(self):
        r,done=capture_all(self.p,self.pc,self.q,self.qc)
        self.assertEqual(r['v1'][0],self.rv);self.assertEqual(r['cg2'][0],self.rc)
        for raw,m in r.values():
            self.assertEqual(git_blob(raw),m['blob']);self.assertLessEqual(m['read_ms'],done)
    def test_full_init_in_memory(self):
        r,done=capture_all(self.p,self.pc,self.q,self.qc)
        a=run(*r['v1'],*r['cg2'],*r['alert'],json.loads(r['base'][0]),json.loads(r['fast'][0]),done,'initialize')
        self.assertEqual(a['events'],[]);self.assertEqual(a['summary']['accepted'],0)
    def test_reject_unpinned_ref(self):
        with self.assertRaisesRegex(ValueError,'INVALID_COMMIT'):pin(self.p,'HEAD')
    def test_reject_wrong_path(self):
        with self.assertRaisesRegex(ValueError,'PATH_NOT_ALLOWED'):capture_one(self.p,self.pc,'v1','.git/config')
    def test_reject_missing_object(self):
        with self.assertRaisesRegex(ValueError,'GIT_READ_FAILURE'):pin(self.p,'f'*40)
    def test_worktree_untouched(self):
        capture_all(self.p,self.pc,self.q,self.qc)
        self.assertEqual(cmd(self.p,'status','--porcelain'),b'');self.assertEqual(cmd(self.q,'status','--porcelain'),b'')
    def test_remote_smoke_fixture_cli(self):
        import sys
        file=Path(__file__).with_name('remote_smoke.py')
        p=subprocess.run([sys.executable,str(file),'--public-repo',str(self.p),'--public-commit',self.pc,
            '--private-repo',str(self.q),'--private-commit',self.qc],capture_output=True,text=True)
        self.assertEqual(p.returncode,0,p.stdout)
        r=json.loads(p.stdout);self.assertEqual(r['status'],'READ_ONLY_ZERO_EVENT_SMOKE_OK')
        self.assertFalse(r['formal_ledger_initialized']);self.assertFalse(r['telegram_enabled'])
    def test_pinned_commit_not_worktree(self):
        (self.p/PATHS['v1'][1]).write_bytes(b'not the pinned content')
        r,_=capture_all(self.p,self.pc,self.q,self.qc);self.assertEqual(r['v1'][0],self.rv)
if __name__=='__main__':unittest.main()
