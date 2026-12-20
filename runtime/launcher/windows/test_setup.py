"""First-run setup regressions; all fixtures are synthetic and asset-free."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace
import zipfile
from backend import Settings
from setup_game import download, unzip, verified_rpx, setup, validate_setup_paths, ensure_importer, importer_ready

class FirstRun(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
    def test_checked_download_and_corrupt_cache_repair(self):
        source=self.root/'source';source.write_bytes(b'verified runtime')
        asset=dict(url=source.as_uri(),sha256=hashlib.sha256(source.read_bytes()).hexdigest())
        out=self.root/'cache/runtime';out.parent.mkdir();out.write_bytes(b'interrupted')
        self.assertEqual(download(asset,out).read_bytes(),source.read_bytes())
        with mock.patch('urllib.request.urlopen',side_effect=AssertionError('cache should be reused')):
            self.assertEqual(download(asset,out),out)
    def test_hash_failure_never_replaces_cached_file(self):
        source=self.root/'source';source.write_bytes(b'bad bytes')
        out=self.root/'cache';out.write_bytes(b'previous')
        with self.assertRaisesRegex(ValueError,'checksum'):
            download(dict(url=source.as_uri(),sha256='0'*64),out)
        self.assertEqual(out.read_bytes(),b'previous')
    def test_downloaded_zip_cannot_escape_tools_folder(self):
        archive=self.root/'test.zip'
        with zipfile.ZipFile(archive,'w') as z:z.writestr('../escape.exe',b'bad')
        with self.assertRaisesRegex(ValueError,'Unsafe'):
            unzip(archive,self.root/'tools')
        self.assertFalse((self.root/'escape.exe').exists())
    def test_no_name_leaves_the_folder(self):
        # (zipfile reads a backslash as a folder on Windows and as a name's character elsewhere: a backslash name
        # that climbs out is refused on both)
        for name in ('/abs.exe','tools/../../up.exe','C:/drive.exe','win\\..\\..\\up.exe'):
            archive=self.root/'test.zip'
            with zipfile.ZipFile(archive,'w') as z:z.writestr('fine.txt',b'ok');z.writestr(name,b'bad')
            with self.assertRaisesRegex(ValueError,'Unsafe'):unzip(archive,self.root/'tools')
            self.assertFalse((self.root/'tools/fine.txt').exists(),name)
        archive=self.root/'test.zip'
        with zipfile.ZipFile(archive,'w') as z:z.writestr('./',b'');z.writestr('a/./b.txt',b'ok')
        unzip(archive,self.root/'tools')
        self.assertEqual((self.root/'tools/a/b.txt').read_bytes(),b'ok')
    def test_valid_tool_zip_extracts(self):
        archive=self.root/'test.zip'
        with zipfile.ZipFile(archive,'w') as z:z.writestr('bin/tool.exe',b'fake')
        unzip(archive,self.root/'tools')
        self.assertEqual((self.root/'tools/bin/tool.exe').read_bytes(),b'fake')
    def test_only_matching_game_revision_is_selected(self):
        wrong=self.root/'base/code/Tekken.rpx';wrong.parent.mkdir(parents=True);wrong.write_bytes(b'base')
        right=self.root/'update/code/Tekken.rpx';right.parent.mkdir(parents=True);right.write_bytes(b'update')
        expected=hashlib.sha256(b'update').hexdigest()
        self.assertEqual(verified_rpx(self.root,expected),right)
        with self.assertRaisesRegex(ValueError,'v16'):verified_rpx(self.root,'0'*64)
    def test_git_too_old_for_setting_safe_directory_is_not_used(self):
        from setup_game import recent_git
        for said,usable in (('git version 2.37.3.windows.1\n',False),('git version 2.38.0\n',True),
                            ('git version 2.56.0.windows.4\n',True),('',False)):
            with mock.patch('shutil.which',return_value='git.exe'), \
                 mock.patch('subprocess.run',return_value=mock.Mock(stdout=said)):
                self.assertEqual(recent_git(),usable,said)
        with mock.patch('shutil.which',return_value=None):self.assertFalse(recent_git())
    def test_missing_inputs_stop_before_downloading_tools(self):
        settings=Settings(self.root/'build-windows-tools',self.root/'config.json',self.root)
        settings.values.update(source='',title='',install='')
        with mock.patch('setup_game.ensure_tools') as tools:
            with self.assertRaises(ValueError):setup(settings,mock.Mock())
            tools.assert_not_called()

class ImporterTools(unittest.TestCase):
    """A launcher folder that did not set up the game (the release .exe after the project ZIP's setup): the game and
    its characters are there, the compiler, numpy and Pillow are not; adding or removing one gets them."""
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);(self.root/'tools').mkdir()
        lock=Path(__file__).resolve().parents[2]/'tools/windows-bootstrap.lock.json'
        (self.root/'tools/windows-bootstrap.lock.json').write_bytes(lock.read_bytes())
        self.settings=Settings(self.root/'build-windows-tools',self.root/'config.json',self.root)
        self.settings.values['tools']=str(self.root/'local/windows-tools')
        self.environment=mock.patch.dict('os.environ');self.environment.start();self.addCleanup(self.environment.stop)
    def module(self,name,text):
        path=self.root/'local/windows-tools/python'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
    def test_probe_reads_the_build_tools_python_folder(self):
        self.module('numpy/__init__.py','raise ImportError("broken")');self.module('PIL/__init__.py','');self.module('PIL/Image.py','')
        self.assertFalse(importer_ready(self.settings))
        self.module('numpy/__init__.py','')
        self.assertTrue(importer_ready(self.settings))
    def test_missing_ones_are_got(self):
        run=mock.Mock()
        with mock.patch('setup_game.download',return_value=self.root/'llvm-mingw.zip') as download, \
             mock.patch('setup_game.unzip') as unzip, mock.patch('setup_game.importer_ready',return_value=False), \
             mock.patch('builtins.print'):
            ensure_importer(self.settings,run)
        self.assertTrue(download.call_args.args[1].name=='llvm-mingw.zip')
        self.assertEqual(unzip.call_args.args[1],self.root/'local/windows-tools')
        command=run.call_args.args[0]
        self.assertEqual(command[1:4],['-m','pip','install'])
        self.assertEqual(command[command.index('--target')+1],str(self.root/'local/windows-tools/python'))
        self.assertEqual(sorted(p.split('==')[0] for p in command[command.index('--target')+2:]),['Pillow','numpy'])
    def test_nothing_is_got_when_there(self):
        clang=self.root/'local/windows-tools/llvm-mingw-20261020-ucrt-x86_64/bin/clang.exe'
        clang.parent.mkdir(parents=True);clang.touch()
        run=mock.Mock()
        with mock.patch('setup_game.download') as download, mock.patch('setup_game.importer_ready',return_value=True):
            ensure_importer(self.settings,run)
        download.assert_not_called();run.assert_not_called()
        import os;self.assertEqual(os.environ['TTT2_HELPER_CC'],str(clang))

    def test_only_what_is_asked_for_is_got(self):
        # (a remove: numpy and Pillow, only when what the packs share is made again; never the compiler)
        run=mock.Mock()
        with mock.patch('setup_game.download') as download, mock.patch('setup_game.unzip') as unzip, \
             mock.patch('setup_game.importer_ready',return_value=False), mock.patch('builtins.print') as said:
            ensure_importer(self.settings,run,False,True)
        download.assert_not_called();unzip.assert_not_called()
        self.assertEqual(run.call_args.args[0][1:4],['-m','pip','install'])
        self.assertEqual([c.args[0] for c in said.call_args_list],['@step tools Getting numpy and Pillow'])
        run=mock.Mock()
        with mock.patch('setup_game.download') as download, mock.patch('setup_game.importer_ready') as ready:
            ensure_importer(self.settings,run,False,False)
        download.assert_not_called();ready.assert_not_called();run.assert_not_called()
    def test_a_probe_that_hangs_is_no_answer(self):
        with mock.patch('subprocess.run',side_effect=subprocess.TimeoutExpired('python',120)):
            self.assertFalse(importer_ready(self.settings))

class Progress(unittest.TestCase):
    """The audit's F9: getting the C compiler (~100 MB, then thousands of files) said only its step, so the launcher's
    bar stood still for minutes. Every download and unpacking says how far it is in bytes (@progress <done>
    <total>), and an unpacking stopped half-way is done again (a Cancel left bin/clang.exe without the rest)."""
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
    def archive(self,name='llvm-mingw.zip',files=None):
        archive=self.root/name
        with zipfile.ZipFile(archive,'w') as z:
            for path,data in (files or {'llvm-mingw-x/bin/clang.exe':b'c'*300000,'llvm-mingw-x/lib/libc.a':b'l'*700000}).items():
                z.writestr(path,data)
        return archive
    def test_a_download_says_how_far_it_is(self):
        from setup_game import download
        source=self.root/'source.zip';source.write_bytes(os.urandom(3*1024*1024+5))
        asset=dict(url=source.as_uri(),sha256=hashlib.sha256(source.read_bytes()).hexdigest())
        seen=[]
        download(asset,self.root/'cache/x.zip',lambda done,total:seen.append((done,total)))
        total=source.stat().st_size
        self.assertEqual(seen[0],(0,total));self.assertEqual(seen[-1],(total,total))
        self.assertEqual([d for d,_ in seen],sorted(d for d,_ in seen))
        self.assertTrue(all(t==total for _,t in seen))
    def test_the_lines_by_default(self):
        from setup_game import download
        source=self.root/'source.zip';source.write_bytes(b'x'*1000)
        asset=dict(url=source.as_uri(),sha256=hashlib.sha256(b'x'*1000).hexdigest())
        with mock.patch('builtins.print') as said:
            download(asset,self.root/'cache/x.zip')
        lines=[c.args[0] for c in said.call_args_list]
        self.assertEqual(lines,['Downloading source.zip','@progress 0 1000','@progress 1000 1000'])
    def test_a_download_that_fails_says_which_and_why(self):
        from setup_game import download
        asset=dict(url=(self.root/'gone.zip').as_uri(),sha256='0'*64)
        with mock.patch('builtins.print'), self.assertRaisesRegex(ValueError,'^gone.zip cannot be downloaded: .+\\.$'):
            download(asset,self.root/'cache/x.zip')
    def test_unpacking_says_how_far_it_is(self):
        seen=[]
        unzip(self.archive(),self.root/'tools',lambda done,total:seen.append((done,total)))
        self.assertEqual(seen[0],(0,1000000));self.assertEqual(seen[-1],(1000000,1000000))
        self.assertEqual((self.root/'tools/llvm-mingw-x/lib/libc.a').stat().st_size,700000)
        from setup_game import unpacked
        self.assertTrue(unpacked(self.root/'tools','llvm-mingw'))
        self.assertEqual(sorted(p.name for p in (self.root/'tools').iterdir()),['llvm-mingw-x'])
    def test_unpacking_stopped_half_way_is_done_again(self):
        from setup_game import unpacked, ensure_compiler
        archive=self.archive()
        real=zipfile.ZipFile.extract
        def stop_at_the_second(reader,item,path):
            if item.filename.endswith('libc.a'): raise KeyboardInterrupt  # (the launcher's Cancel)
            return real(reader,item,path)
        tools=self.root/'tools'
        with mock.patch('zipfile.ZipFile.extract',stop_at_the_second), mock.patch('builtins.print'), \
             self.assertRaises(KeyboardInterrupt):
            unzip(archive,tools)
        self.assertTrue((tools/'llvm-mingw-x/bin/clang.exe').is_file())
        self.assertFalse(unpacked(tools,'llvm-mingw'))
        settings=SimpleNamespace(root=self.root)
        lock={'compiler':{'url':'unused','sha256':'0'*64,'folder':'llvm-mingw-x'}}
        with mock.patch('setup_game.download',return_value=archive) as download, mock.patch('builtins.print') as said:
            ensure_compiler(settings,lock,tools)
        download.assert_called_once()
        self.assertTrue(unpacked(tools,'llvm-mingw'))
        self.assertEqual((tools/'llvm-mingw-x/lib/libc.a').stat().st_size,700000)
        steps=[c.args[0] for c in said.call_args_list if c.args[0].startswith('@step')]
        self.assertEqual(steps,['@step tools Getting the C compiler','@step tools Unpacking the C compiler'])
        with mock.patch('setup_game.download') as download:
            ensure_compiler(settings,lock,tools)
        download.assert_not_called()
    def test_pip_says_how_far_its_downloads_are(self):
        from setup_game import pip_install
        import importlib.metadata
        for version,raw in (('26.2.2',True),('24.1',True),('24.0',False),('nonsense',False)):
            with mock.patch('importlib.metadata.version',return_value=version):
                command=pip_install(self.root/'python',['numpy==2.3.4'])
            self.assertEqual('--progress-bar' in command,raw,version)
            if raw: self.assertEqual(command[command.index('--progress-bar')+1],'raw')
            self.assertEqual(command[command.index('--target')+1:],[str(self.root/'python'),'numpy==2.3.4'])
        with mock.patch('importlib.metadata.version',side_effect=importlib.metadata.PackageNotFoundError('pip')):
            self.assertNotIn('--progress-bar',pip_install(self.root/'python',[]))

class PathPreflight(unittest.TestCase):
    def settings(self, root='D:/TTT2', tools='D:/TTT2/local/windows-tools'):
        from types import SimpleNamespace
        return SimpleNamespace(root=root, values={'tools':tools})
    def test_short_project_and_tools_are_accepted(self):
        validate_setup_paths(self.settings())
    def test_reported_nested_project_is_rejected_with_user_instructions(self):
        root='D:/Nuova cartella/' + 'Tekken-Tag-2-Ultimate-Edition-codex-native-windows-t7-reina(1)/' + 'Tekken-Tag-2-Ultimate-Edition-codex-native-windows-t7-reina'
        with self.assertRaisesRegex(ValueError, 'D:/TTT2'):
            validate_setup_paths(self.settings(root))
    def test_custom_tools_path_is_checked_separately(self):
        with self.assertRaisesRegex(ValueError,'tools folder path'):
            validate_setup_paths(self.settings(tools='D:/'+'x'*160))
    def test_letters_cmd_cannot_read_are_rejected(self):
        # (A tester's: CMake's batch files lost the à, "path not found".)
        root='C:/Users/Player/Desktop/Novit\u00e0/Tekken-Tag-2-Ultimate-Edition-dev-0-4-0'
        with self.assertRaisesRegex(ValueError, 'project folder path has letters .*\\(\u00e0\\).*C:/TTT2'):
            validate_setup_paths(self.settings(root, tools='C:/TTT2/local/windows-tools'))
        with self.assertRaisesRegex(ValueError, 'Windows tools folder path has letters'):
            validate_setup_paths(self.settings(tools='C:/Users/Jos\u00e9/tools'))
    def test_install_folder_the_installer_cannot_be_given(self):
        settings=self.settings(); settings.values.update(install='C:/\u6e38\u620f', source='C:/TTT2.wua')
        with self.assertRaisesRegex(ValueError, 'installation folder path has letters'):
            validate_setup_paths(settings)
        settings.values['install']='C:/Users/Player/Desktop/Novit\u00e0/TTT2'
        validate_setup_paths(settings)
    def test_windows_utf16_length_is_used(self):
        with self.assertRaisesRegex(ValueError,'project folder path'):
            validate_setup_paths(self.settings(root='D:/'+'\U0001f600'*55))

class DependencyCheckout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import importlib.util
        path=Path(__file__).resolve().parents[2]/'tools/setup_deps.py'
        spec=importlib.util.spec_from_file_location('dependency_setup_tested',path)
        cls.module=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.module)
    def test_windows_git_gets_process_local_longpath_option(self):
        with mock.patch.object(self.module.os,'name','nt'), mock.patch.object(self.module.subprocess,'run') as run:
            self.module.git('dependency','status')
            self.assertEqual(run.call_args.args[0][:5],['git','-c','safe.directory=*','-c','core.longpaths=true'])
    def test_windows_git_trusts_the_windows_certificate_store(self):
        # a stale http.sslCAInfo in the user's or the PC-wide Git settings (a former Git for Windows') stopped every
        # download; Windows' own store, as curl.exe has it, is used instead and that bundle setting is ignored
        with mock.patch.object(self.module.os,'name','nt'), mock.patch.object(self.module.subprocess,'run') as run, \
                mock.patch.object(self.module,'git_for_windows',return_value=True):
            self.module.git('dependency','fetch')
            command=run.call_args.args[0]
            self.assertEqual(command[command.index('-C'):],['-C','dependency','fetch'])
            options=command[1:command.index('-C')]
            self.assertIn('http.sslBackend=schannel',options);self.assertIn('http.schannelUseSSLCAInfo=false',options)
            self.assertTrue(all(options[k]=='-c' for k in range(0,len(options),2)))
    def test_other_windows_gits_keep_their_own_certificates(self):
        # MSYS2's or Cygwin's Git has no Windows TLS backend: http.sslBackend=schannel would stop it
        with mock.patch.object(self.module.os,'name','nt'), mock.patch.object(self.module.subprocess,'run') as run, \
                mock.patch.object(self.module,'git_for_windows',return_value=False):
            self.module.git('dependency','fetch')
            self.assertNotIn('http.sslBackend=schannel',run.call_args.args[0])
    def test_git_for_windows_is_told_by_its_version(self):
        from types import SimpleNamespace
        for said,expected in (('git version 2.56.0.windows.1\n',True),('git version 2.47.1\n',False)):
            self.module.git_for_windows.cache_clear()
            with mock.patch.object(self.module.subprocess,'run',return_value=SimpleNamespace(stdout=said)):
                self.assertEqual(self.module.git_for_windows(),expected)
        self.module.git_for_windows.cache_clear()
        with mock.patch.object(self.module.subprocess,'run',side_effect=OSError):
            self.assertFalse(self.module.git_for_windows())
        self.module.git_for_windows.cache_clear()
    def test_linux_git_keeps_its_own_certificates(self):
        with mock.patch.object(self.module.os,'name','posix'), mock.patch.object(self.module.subprocess,'run') as run:
            self.module.git('dependency','fetch')
            self.assertEqual(run.call_args.args[0],['git','-c','safe.directory=*','-C','dependency','fetch'])
    def test_only_missing_files_are_restored(self):
        from types import SimpleNamespace
        with mock.patch.object(self.module.os,'name','nt'), mock.patch.object(self.module,'git',return_value=SimpleNamespace(stdout='source/missing header.h\0')) as git:
            self.module.repair_missing_windows_files('dependency')
            self.assertEqual(git.call_args_list[1].args,('dependency','restore','--source=HEAD','--worktree','--','source/missing header.h'))
    def test_linux_checkout_behavior_is_unchanged(self):
        with mock.patch.object(self.module.os,'name','posix'), mock.patch.object(self.module,'git') as git:
            self.module.repair_missing_windows_files('dependency')
            git.assert_not_called()
    # tools/setup_deps.py where Git calls every folder someone else's (an exFAT or FAT32 drive, a drive from another
    # PC), after setups that stopped there: the library folders they left (only .git; empty) are downloaded again.
    def test_unfinished_download_on_a_drive_git_calls_foreign(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);root=Path(temp.name)
        def git(folder,*args):
            return subprocess.run(['git','-c','user.name=test','-c','user.email=test@example.com','-c','commit.gpgsign=false',
                                   '-C',str(folder),*args],check=True,capture_output=True,text=True).stdout.strip()
        source=root/'source';source.mkdir();git(source,'init','-q');(source/'file').write_text('pinned')
        git(source,'add','file');git(source,'commit','-q','-m','pinned')
        project=root/'project';(project/'tools').mkdir(parents=True)
        shutil.copy2(Path(__file__).resolve().parents[2]/'tools/setup_deps.py',project/'tools')
        pinned=dict(url=str(source),revision=git(source,'rev-parse','HEAD'))
        (project/'dependencies.lock.json').write_text(json.dumps({'Library':pinned,'Empty':pinned}))
        left=project/'third_party/Library';left.mkdir(parents=True);git(left,'init','-q')
        (project/'third_party/Empty').mkdir()
        result=subprocess.run([sys.executable,str(project/'tools/setup_deps.py')],capture_output=True,text=True,
                              env=dict(os.environ,GIT_TEST_ASSUME_DIFFERENT_OWNER='1'))
        self.assertEqual(result.returncode,0,result.stderr)
        for name in ('Library','Empty'):self.assertEqual((project/'third_party'/name/'file').read_text(),'pinned')
    # the launcher's own (SDL's source, built into its release programs) only with --launcher: a player's game setup
    # (setup_deps.py --windows) never downloads it
    def test_launcher_dependencies_only_when_asked(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);root=Path(temp.name)
        def git(folder,*args):
            return subprocess.run(['git','-c','user.name=test','-c','user.email=test@example.com','-c','commit.gpgsign=false',
                                   '-C',str(folder),*args],check=True,capture_output=True,text=True).stdout.strip()
        source=root/'source';source.mkdir();git(source,'init','-q');(source/'file').write_text('pinned')
        git(source,'add','file');git(source,'commit','-q','-m','pinned')
        project=root/'project';(project/'tools').mkdir(parents=True)
        shutil.copy2(Path(__file__).resolve().parents[2]/'tools/setup_deps.py',project/'tools')
        pinned=dict(url=str(source),revision=git(source,'rev-parse','HEAD'))
        (project/'dependencies.lock.json').write_text(json.dumps({'Game':pinned}))
        (project/'dependencies.windows.lock.json').write_text(json.dumps({'WindowsGame':pinned}))
        (project/'dependencies.launcher.lock.json').write_text(json.dumps({'SDL':pinned}))
        def setup(*args):
            result=subprocess.run([sys.executable,str(project/'tools/setup_deps.py'),*args],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            return sorted(path.name for path in (project/'third_party').iterdir())
        self.assertEqual(setup('--windows'),['Game','WindowsGame'])
        self.assertEqual(setup('--launcher'),['Game','SDL','WindowsGame'])
        self.assertEqual((project/'third_party/SDL/file').read_text(),'pinned')
    def test_repository_pins_sdl_for_the_launcher(self):
        root=Path(__file__).resolve().parents[2]
        pins=json.loads((root/'dependencies.launcher.lock.json').read_text())
        # (the same SDL as the Windows game's, tools/setup_windows_runtime.ps1: release-3.4.18)
        self.assertEqual(pins['SDL'],{'url':'https://github.com/libsdl-org/SDL.git',
                                      'revision':'829a65d769d935c4852f8159e964312c0957260a'})
        self.assertNotIn('SDL',json.loads((root/'dependencies.lock.json').read_text()))
        self.assertNotIn('SDL',json.loads((root/'dependencies.windows.lock.json').read_text()))

if __name__=='__main__':unittest.main()
