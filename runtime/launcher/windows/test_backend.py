"""Contract tests for launcher paths and actual backend command arguments."""
import contextlib
import io
from pathlib import Path
import os
import sys
from types import SimpleNamespace
import tempfile
import unittest
from unittest import mock
import backend
from backend import Settings, write_json
# T8Extraction patches ttt2char before worker() puts tools/characters on the path.
sys.path.append(str(Path(__file__).resolve().parents[2] / 'tools/characters'))

class LauncherBackend(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name); self.build=self.root/'build'
        self.build.mkdir(); self.config=self.root/'settings.json'
        self.settings=Settings(self.build,self.config,self.root)
        self.settings.values.update(data=str(self.root/'TTT2Ultimate'),packs=str(self.root/'packs'),saves=str(self.root/'saves'),install='')
    def make_title(self,path):
        (path/'code').mkdir(parents=True); (path/'code/Tekken.rpx').touch()
        (path/'content/hdd').mkdir(parents=True); (path/'content/hdd/data000.ofs').touch()
    def test_build_tools_are_found_for_both_cmake_cache_types(self):
        compiler=self.root/'tools/llvm-mingw-20261020-ucrt-x86_64/bin/clang++.exe'
        for kind in ('FILEPATH','STRING'):
            (self.build/'CMakeCache.txt').write_text('CMAKE_CXX_COMPILER:'+kind+'='+str(compiler))
            self.assertEqual(Settings(self.build,self.config,self.root).values['tools'],str(self.root/'tools'))
    def test_paths_persist_without_changing_parent_environment(self):
        self.settings.save(); other=Settings(self.build,self.config,self.root)
        self.assertEqual(other.values,self.settings.values)
        before=dict(os.environ); env=other.environment()
        self.assertEqual(dict(os.environ),before)
        self.assertEqual(env['TTT2_CHARACTERS'],str(self.root/'packs'))
        self.assertEqual(env['TTT2_SAVE_DIR'],str(self.root/'saves'))
        self.assertEqual(env['LOCALAPPDATA'],str(self.root))
    def test_invalid_paths_do_not_replace_working_configuration(self):
        self.settings.save(); before=self.config.read_bytes()
        self.settings.values['packs']='relative/pack'
        with self.assertRaises(ValueError): self.settings.save()
        self.assertEqual(self.config.read_bytes(),before)
    def test_development_game_gets_source_argument_without_shell(self):
        exe=self.build/'ttt2-ultimate.exe';exe.touch()
        archive=self.root/'game with spaces & chars.wua';archive.touch()
        self.settings.values['source']=str(archive)
        self.assertEqual(self.settings.game_command(),[str(exe),str(archive)])
    def test_installed_game_needs_marker_and_executable(self):
        install=self.root/'installed';install.mkdir();self.settings.values['install']=str(install)
        (install/'.ttt2-install').touch()
        with self.assertRaises(ValueError):self.settings.game_command()
        (install/'TTT2 Ultimate.exe').touch()
        self.assertEqual(self.settings.game_command(),[str(install/'TTT2 Ultimate.exe')])
    def test_import_and_remove_share_the_production_entrypoint(self):
        title=self.root/'title';self.make_title(title);self.settings.values['title']=str(title)
        cmd=self.settings.import_command(['akuma','reina'])
        self.assertEqual(cmd[3:5],['akuma','reina'])
        self.assertEqual(cmd[cmd.index('--game')+1],str(title))
        self.assertEqual(cmd[cmd.index('--out')+1],str(self.root/'packs'))
        self.assertIn('--progress',cmd)
        self.assertIn('--remove',self.settings.import_command(['geese'],True))
        self.assertTrue(cmd[2].endswith('import_character.py'))
        self.assertEqual(cmd[cmd.index('--outfits')+1],'none')
        cmd=self.settings.import_command(['akuma','reina'],outfits='akuma')
        self.assertEqual(cmd[cmd.index('--outfits')+1],'akuma')
        self.assertNotIn('--outfits',self.settings.import_command(['geese'],True))
    def test_finishing_only_makes_what_they_share_again(self):
        # (an add or update stopped in its last step: --only-shared, the copies as an import's, no outfits)
        title=self.root/'title';self.make_title(title);self.settings.values['title']=str(title)
        self.settings.copies={'tekken3':'D:/ps1/Tekken 3.cue','3ds':''}
        cmd=self.settings.import_command(['gon','reina'],only_shared=True)
        self.assertEqual(cmd[3:5],['gon','reina'])
        self.assertIn('--only-shared',cmd);self.assertIn('--progress',cmd)
        self.assertNotIn('--outfits',cmd);self.assertNotIn('--remove',cmd)
        self.assertEqual(cmd[cmd.index('--tekken3')+1],'D:/ps1/Tekken 3.cue')
        self.assertNotIn('--only-shared',self.settings.import_command(['gon']))
        with self.assertRaises(ValueError):self.settings.import_command([],only_shared=True)
    def test_the_copies_chosen_for_tekken3_reach_the_importer(self):
        # (main.py --tekken3 / --3ds: the launcher's settings) an import and the status get them, a removal not
        title=self.root/'title';self.make_title(title);self.settings.values['title']=str(title)
        self.assertNotIn('--tekken3',self.settings.import_command(['gon']))
        self.settings.copies={'tekken3':'D:/ps1/Tekken 3.cue','3ds':''}
        cmd=self.settings.import_command(['gon'])
        self.assertEqual(cmd[cmd.index('--tekken3')+1],'D:/ps1/Tekken 3.cue')
        self.assertNotIn('--3ds',cmd)
        self.settings.copies['3ds']='D:/3ds/gon.3ds'
        cmd=self.settings.import_command(['gon'])
        self.assertEqual(cmd[cmd.index('--3ds')+1],'D:/3ds/gon.3ds')
        self.assertNotIn('--tekken3',self.settings.import_command(['gon'],True))
        with mock.patch.object(backend.subprocess,'run',return_value=mock.Mock(stdout='{}',stderr='',returncode=0)) as run:
            backend.importer(self.settings,'status')
            backend.importer(self.settings,'owned')
        status,owned=(c.args[0] for c in run.call_args_list)
        self.assertEqual(status[status.index('--3ds')+1],'D:/3ds/gon.3ds')
        self.assertNotIn('--tekken3',owned)
        self.assertNotIn('--look',status)
        # (the look switch: main.py --look, passed on to an import and the status as the Linux launcher passes it)
        self.settings.copies['look']='tekken3'
        cmd=self.settings.import_command(['gon'])
        self.assertEqual(cmd[cmd.index('--look')+1],'tekken3')
        self.assertNotIn('--look',self.settings.import_command(['gon'],True))
        with mock.patch.object(backend.subprocess,'run',return_value=mock.Mock(stdout='{}',stderr='',returncode=0)) as run:
            backend.importer(self.settings,'status')
        status=run.call_args.args[0]
        self.assertEqual(status[status.index('--look')+1],'tekken3')
        self.assertEqual(status[status.index('--3ds')+1],'D:/3ds/gon.3ds')
    def test_incomplete_title_and_empty_selection_are_rejected(self):
        with self.assertRaises(ValueError):self.settings.import_command(['reina'])
        with self.assertRaises(ValueError):self.settings.import_command([])
    def test_installed_title_wins_over_old_extraction(self):
        install=self.root/'installed';self.make_title(install/'game')
        (install/'.ttt2-install').touch();self.settings.values['install']=str(install)
        self.assertEqual(self.settings.title(),install/'game')
    def test_install_update_use_production_installer(self):
        exe=self.build/'ttt2-ultimate.exe';exe.touch();archive=self.root/'game.wua';archive.touch()
        folder=self.root/'destination';self.settings.values.update(source=str(archive),install=str(folder))
        self.assertEqual(self.settings.installer_command(),[str(exe),'--install',str(archive),str(folder)])
        with self.assertRaises(ValueError):self.settings.installer_command(True)
        folder.mkdir();(folder/'.ttt2-install').touch()
        self.assertEqual(self.settings.installer_command(True),[str(exe),'--update',str(folder)])

    def test_game_update_needs_an_installed_game(self):
        from backend import worker, installed_by
        with self.assertRaisesRegex(ValueError, 'Set up the game first'):
            worker(self.settings, 'upgrade', [])
        self.assertEqual(installed_by(self.settings), '')
    def test_build_needs_the_libraries_set_up_prepares(self):
        from backend import worker
        cmake=Path(self.settings.values['tools'])/'python/cmake/data/bin/cmake.exe'
        cmake.parent.mkdir(parents=True);cmake.touch()
        with self.assertRaisesRegex(ValueError, 'Use Set Up Game'):
            worker(self.settings, 'build', [])
    def test_build_says_its_step_before_it_runs(self):
        # (More > Build: the launcher's bar moves with Ninja's count in the worker's "build" step, as in Set Up Game.)
        from backend import worker
        cmake=Path(self.settings.values['tools'])/'python/cmake/data/bin/cmake.exe'
        cmake.parent.mkdir(parents=True);cmake.touch()
        shaderc=self.root/'build-windows-shaderc/libshaderc/libshaderc_shared.dll'
        shaderc.parent.mkdir(parents=True);shaderc.touch()
        out=io.StringIO();said=[]
        with contextlib.redirect_stdout(out), \
             mock.patch('backend.run_command', side_effect=lambda command, settings: said.append(out.getvalue())), \
             mock.patch('self_update.files_id', return_value='0.9.0'):
            worker(self.settings, 'build', [])
        self.assertEqual(said, ['@step build Building the Windows game\n'])
    def test_only_release_exe_updates_itself(self):
        from backend import worker
        with mock.patch.dict(os.environ, {'TTT2_LAUNCHER_EXE': ''}), self.assertRaisesRegex(ValueError, 'release .exe'):
            worker(self.settings, 'launcher', [])
        with mock.patch.dict(os.environ, {'TTT2_LAUNCHER_EXE': ''}), self.assertRaisesRegex(ValueError, 'test build'):
            worker(self.settings, 'files', [])
    def test_files_worker_says_when_the_program_is_the_exes(self):
        # (The new launcher's env says its program is built into the .exe; update_files refuses
        # changes to it then.)
        from backend import worker
        import self_update
        for value, expected in (('1', True), ('', False)):
            with mock.patch.dict(os.environ, {self_update.PROGRAM_IN_EXE_VARIABLE: value}), \
                    mock.patch.object(self_update, 'running_exe', return_value='C:/x.exe'), \
                    mock.patch.object(self_update, 'test_branch', return_value='dev-test'), \
                    mock.patch.object(self_update, 'update_files') as update:
                worker(self.settings, 'files', [])
            self.assertEqual(update.call_args.kwargs, {'program_in_exe': expected})
    def test_failure_says_what_failed(self):
        from backend import failure
        ctest = ['94% tests passed, 1 tests failed out of 17', '', 'The following tests FAILED:',
                 '\t 12 - noctis_assault_test (Not Run)', '\t 13 - title_test (Failed)', 'Errors while running CTest']
        self.assertEqual(failure(ctest), 'Failed checks: noctis_assault_test (Not Run), title_test.')
        ninja = ['[377/380] Building CXX object practice.cpp.obj', 'FAILED: [code=1] practice.cpp.obj',
                 "C:/TTT2/runtime/src/title/practice.cpp:158:44: error: use of undeclared identifier 'memmem'",
                 '1 error generated.']
        self.assertEqual(failure(ninja), "Build error: C:/TTT2/runtime/src/title/practice.cpp:158:44: error: use of "
                                         "undeclared identifier 'memmem'")
        self.assertEqual(failure(['Configure failed']), '')

class InstallFolderWithAccent(unittest.TestCase):
    """A tester's: the game installed into a folder with an à, which the installer printed and recorded in the ANSI
    code page; the launcher read it as UTF-8, kept a folder with U+FFFD and offered Set Up Game again."""
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root=Path(temp.name); self.local=self.root/'Local'; (self.local/'TTT2Ultimate').mkdir(parents=True)
        self.game=self.root/'Desktop/Novit\u00e0/TTT2'; self.game.mkdir(parents=True)
        (self.game/'.ttt2-install').write_text('complete')
        environment=mock.patch.dict(os.environ,LOCALAPPDATA=str(self.local)); environment.start(); self.addCleanup(environment.stop)
        self.project=self.root/'launcher'; (self.project/'local').mkdir(parents=True)
    def settings(self):
        return Settings(self.project/'build',None,self.project)
    def test_installer_output_in_the_ansi_code_page(self):
        from backend import decoded, run_command
        self.assertEqual(decoded('@folder C:\\Novit\u00e0'.encode('cp1252')), '@folder C:\\Novit\u00e0')
        self.assertEqual(decoded('Novit\u00e0'.encode('utf-8')), 'Novit\u00e0')
        settings=self.settings(); settings.values['install']=''
        script='import sys; sys.stdout.buffer.write(b"@folder " + sys.argv[1].encode("cp1252") + b"\\r\\n")'
        with mock.patch('builtins.print'):
            run_command([sys.executable,'-c',script,str(self.game)],settings)
        self.assertEqual(settings.values['install'],str(self.game))
        self.assertEqual(self.settings().installed(),self.game)
    def test_record_in_the_ansi_code_page_is_read(self):
        (self.local/'TTT2Ultimate/installed').write_bytes(str(self.game).encode('cp1252')+b'\n')
        self.assertEqual(self.settings().installed(),self.game)
    def test_setting_read_wrongly_before_is_repaired(self):
        from backend import write_json
        write_json(self.project/'local/windows-launcher.json',{'install':str(self.game).replace('\u00e0','\ufffd')})
        self.assertEqual(self.settings().installed(),self.game)
        (self.local/'TTT2Ultimate/installed').write_bytes(str(self.game).encode('cp1252')+b'\n')
        self.assertEqual(self.settings().installed(),self.game)
    def test_letters_the_code_page_has_not(self):
        from backend import unreadable_letters
        self.assertEqual(unreadable_letters('C:/Novit\u00e0/Jos\u00e9'),'')
        self.assertEqual(unreadable_letters('C:/\u6e38\u620f/TTT2'),'\u620f\u6e38')

class OlderGame(unittest.TestCase):
    """Testers played packs of the 0.6.2 importer on a game an 0.5.1 launcher built (the launcher had updated itself,
    the game only says an update is ready): no summons or effects, other hit reactions. While the game is from an
    older launcher, Play and adding or updating characters wait for its Update."""
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root=Path(temp.name); self.build=self.root/'build-windows-tools'; self.build.mkdir()
        (self.root/'launcher/builder').mkdir(parents=True)
        (self.root/'launcher/builder/CMakeLists.txt').write_text('set(TTT2_LAUNCHER_VERSION 0.6.2)\n')
        self.settings=Settings(self.build,self.root/'settings.json',self.root)
        self.game=self.root/'game'; self.game.mkdir()
        self.settings.values.update(data=str(self.root/'TTT2Ultimate'),packs=str(self.root/'packs'),
                                    saves=str(self.root/'saves'),install=str(self.game),tools=str(self.root/'tools'))
    def built(self,files):
        (self.build/'ttt2-installed-version.txt').write_text(files+'\n',encoding='utf-8')
    def test_only_an_older_version_is_blocked(self):
        from backend import older_game
        release='0.6.2 d9258007cb1c9533303c4fb917898bec14e19873'
        self.built('0.5.1 79795183ad3a7f9fd51a4c8d2a8cd1b3fde3e6a1')
        self.assertEqual(older_game(self.settings,release),'',"no game installed (a fresh setup): nothing waits")
        (self.game/'.ttt2-install').touch()
        self.assertEqual(older_game(self.settings,release),'0.5.1')
        self.assertEqual(older_game(self.settings,'0.6.2'),'0.5.1')
        for game,why in (('0.6.2 d9258007cb1c9533303c4fb917898bec14e19873','the game is current'),
                         ('0.6.2 0123456789abcdef0123456789abcdef01234567','a test build\'s other commit'),
                         ('0.6.2','the same version'),('0.7.0','a newer version'),
                         ('0.10.0 aaaaaaa','numbers, not text'),('next','not a version')):
            self.built(game); self.assertEqual(older_game(self.settings,release),'',why)
        self.built('0.9.1'); self.assertEqual(older_game(self.settings,'0.10.0'),'0.9.1')
        (self.build/'ttt2-installed-version.txt').unlink()
        self.assertEqual(older_game(self.settings,release),'',"what built it is not known")
    def test_note(self):
        from backend import older_game_note
        note=older_game_note('0.5.1','0.6.2 d9258007cb1c9533303c4fb917898bec14e19873')
        self.assertIn('(0.5.1; this one is 0.6.2)',note)
        self.assertIn('update it to play and to add or update characters',note)
        self.assertNotIn('ttt2',note.lower())
    def test_the_game_update_ends_the_wait(self):
        # (The game card's Update: setup_game.upgrade, then what the game is from is recorded.)
        from backend import older_game, worker
        import self_update
        (self.game/'.ttt2-install').touch(); self.built('0.5.1')
        files=self_update.files_id(self.root)
        self.assertEqual(older_game(self.settings,files),'0.5.1')
        with mock.patch('setup_game.upgrade') as upgrade, mock.patch.dict(os.environ), \
             mock.patch.object(sys,'path',sys.path[:]):
            worker(self.settings,'upgrade',[])
        upgrade.assert_called_once()
        self.assertEqual((self.build/'ttt2-installed-version.txt').read_text().strip(),'0.6.2')
        self.assertEqual(older_game(self.settings,files),'')

class T8Extraction(unittest.TestCase):
    def packs(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        return temp.name
    def extract(self, names, complete=True):
        from backend import worker
        from ttt2char.tekken8 import autodump as t8
        settings = mock.Mock()
        settings.root = Path(__file__).resolve().parents[2]
        settings.values = {'tools': str(settings.root / 'local/windows-tools')}
        settings.environment.return_value = {}
        settings.import_command.return_value = ['python', '-u', 'import_character.py', *names]
        game = SimpleNamespace(game='fake-game', library='fake-library')
        with mock.patch.object(t8, 'find_tekken8', return_value=game), \
             mock.patch.object(t8, 'dump') as dump, \
             mock.patch.object(t8, 'game_version', return_value='test'), \
             mock.patch.object(t8, 'saved_files', return_value=[]) as saved, \
             mock.patch.object(t8, 'whole', return_value=complete), \
             mock.patch('backend.tekken8_saves', return_value=True), \
             mock.patch('runpy.run_path') as run, \
             mock.patch('setup_game.ensure_importer') as tools, \
             mock.patch.object(sys, 'argv', sys.argv[:]), \
             mock.patch.object(sys, 'path', sys.path[:]):
            if complete:
                worker(settings, 'import', names)
                run.assert_called_once()
                tools.assert_called_once()
            else:
                with self.assertRaisesRegex(RuntimeError, 'Azucena extraction is incomplete'):
                    worker(settings, 'import', names)
                run.assert_not_called()
            return dump.call_args, saved.call_args_list

    def test_azucena_and_reina_are_extracted_together(self):
        call, saved = self.extract(['azucena', 'reina'])
        self.assertEqual(call.args, ([29, 28],))
        self.assertNotIn(29, call.kwargs['references'])
        self.assertNotIn(28, call.kwargs['references'])
        self.assertEqual([c.args[0] for c in saved], ['cat', 'zbr'])

    def test_finishing_a_tekken8_fighter_saves_nothing(self):
        # (the 'shared' worker: their pack is made, so Tekken 8 is never run for it)
        from backend import worker
        from ttt2char.tekken8 import autodump as t8
        settings = mock.Mock()
        settings.root = Path(__file__).resolve().parents[2]
        settings.values = {'tools': str(settings.root / 'local/windows-tools'), 'packs': self.packs()}
        settings.environment.return_value = {}
        settings.import_command.return_value = ['python', '-u', 'import_character.py', 'reina', '--only-shared']
        with mock.patch.object(t8, 'dump') as dump, mock.patch.object(t8, 'find_tekken8') as find, \
             mock.patch('runpy.run_path') as run, mock.patch('setup_game.ensure_importer'), \
             mock.patch.object(sys, 'argv', sys.argv[:]), mock.patch.object(sys, 'path', sys.path[:]):
            worker(settings, 'shared', ['reina'])
        dump.assert_not_called(); find.assert_not_called(); run.assert_called_once()
        self.assertEqual(settings.import_command.call_args.kwargs.get('only_shared'), True)

    def test_incomplete_azucena_does_not_start_import(self):
        self.extract(['azucena'], complete=False)

    def test_a_failed_save_says_why(self):
        from backend import worker
        from ttt2char.tekken8 import autodump as t8
        settings = mock.Mock()
        settings.root = Path(__file__).resolve().parents[2]
        settings.values = {'tools': str(settings.root / 'local/windows-tools')}
        settings.environment.return_value = {}
        settings.import_command.return_value = ['python', '-u', 'import_character.py', 'clive']
        out = io.StringIO()
        with mock.patch.object(t8, 'find_tekken8', return_value=SimpleNamespace(game='g', library='l')), \
             mock.patch.object(t8, 'dump', side_effect=t8.DumpError('this Tekken 8 build is not known')), \
             mock.patch('backend.tekken8_saves', return_value=True), \
             mock.patch('runpy.run_path') as run, mock.patch('setup_game.ensure_importer'), \
             mock.patch.object(sys, 'argv', sys.argv[:]), mock.patch.object(sys, 'path', sys.path[:]), \
             contextlib.redirect_stdout(out):
            with self.assertRaises(t8.DumpError):
                worker(settings, 'import', ['clive'])
        run.assert_not_called()
        self.assertIn('@error this Tekken 8 build is not known\n', out.getvalue())


SAVING_TEKKEN8 = ('@step dump Saving what Tekken 8 has only while it runs (it runs hidden in the background for a '
                  'minute)')


def make_pack(folder, name, source=True, current=True):
    """A pack of fighter `name` in characters folder `folder` (made-up files: a character.ini, its copy of what
    shared/ takes from its game when `source`)."""
    from ttt2char import pack
    from ttt2char.characters import definition
    d = definition(name)
    path = Path(folder) / d.CODE
    path.mkdir(parents=True)
    (path / 'character.ini').write_text('code=%s\ndonor=law\nformat=%d\n' % (d.CODE, 1 if current else 0))
    if source:
        (path / pack.SOURCE).mkdir()
        for picture in pack.source_pictures(d):
            (path / pack.SOURCE / pack.source_name(picture)).write_bytes(b'made up')
    return path


class Tekken8Saving(unittest.TestCase):
    """The audit's F8: a Tekken 8 fighter's add ran Tekken 8 hidden (a minute and more) before the importer with no
    step line, so the launcher said "Starting…" all along. It says what the importer says for its own saving."""
    def settings(self):
        settings = mock.Mock()
        settings.root = Path(__file__).resolve().parents[2]
        settings.values = {'tools': str(settings.root / 'local/windows-tools')}
        settings.environment.return_value = {}
        settings.import_command.return_value = ['python', '-u', 'import_character.py', 'reina']
        return settings
    def add(self, saves):
        from backend import worker
        from ttt2char.tekken8 import autodump as t8
        out, seen = io.StringIO(), []
        dump = lambda *args, **kwargs: seen.append(out.getvalue())   # (what was said before Tekken 8 ran)
        with mock.patch.object(t8, 'find_tekken8', return_value=SimpleNamespace(game='g', library='l')), \
             mock.patch.object(t8, 'dump', side_effect=dump), mock.patch.object(t8, 'game_version', return_value='v'), \
             mock.patch.object(t8, 'saved_files', return_value=[]), mock.patch.object(t8, 'whole', return_value=True), \
             mock.patch('backend.tekken8_saves', return_value=saves) as plan, \
             mock.patch('runpy.run_path') as run, mock.patch('setup_game.ensure_importer'), \
             mock.patch.object(sys, 'argv', sys.argv[:]), mock.patch.object(sys, 'path', sys.path[:]), \
             contextlib.redirect_stdout(out):
            worker(self.settings(), 'import', ['reina'])
        run.assert_called_once()
        self.assertEqual(plan.call_args.args[2], [28])
        return seen[0], out.getvalue()
    def test_the_step_is_said_before_tekken8_runs(self):
        before, said = self.add(True)
        self.assertEqual(before.splitlines(), [SAVING_TEKKEN8])
        self.assertEqual(said.count('@step dump '), 1)
    def test_no_step_when_it_has_nothing_to_save(self):
        before, said = self.add(False)
        self.assertNotIn('@step dump', said)
    def test_what_it_reads_decides(self):
        # (its plan, in a movesets folder of the test's: nothing saved yet, so it reads them)
        from backend import tekken8_saves
        from ttt2char.tekken8 import autodump as t8
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        game = SimpleNamespace(game='g', library='l')
        with mock.patch.object(t8, 'MOVESETS', temp.name), mock.patch.object(t8, 'game_version', return_value={'build': '1'}):
            self.assertTrue(tekken8_saves(t8, game, [28], [29]))
            with mock.patch.object(t8, 'plan', return_value=([], False, {})) as plan:
                self.assertFalse(tekken8_saves(t8, game, [28], [29]))
            self.assertEqual(plan.call_args.args[:2], ([28], [29]))
            self.assertEqual(plan.call_args.args[3], os.path.abspath(temp.name))
            with mock.patch.object(t8, 'plan', return_value=([(28, False)], False, {})):
                self.assertTrue(tekken8_saves(t8, game, [28], [29]))
            with mock.patch.object(t8, 'plan', side_effect=KeyError('fighters')):
                self.assertTrue(tekken8_saves(t8, game, [28], [29]), 'when it cannot tell, it says it')


class ImporterNeeds(unittest.TestCase):
    """The audit's F9: Remove got the C compiler (~100 MB) first when it was missing, though removing compiles
    nothing. What the task needs: an add the compiler, numpy and Pillow; a remove numpy and Pillow only when what
    the packs left share is made again, finishing ('shared') always; the compiler then only for a Tekken 8 pack
    without its copy of what it takes from its game (its game's files are read: their decompressor is built)."""
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.packs = Path(temp.name) / 'characters'; self.packs.mkdir()
        self.settings = SimpleNamespace(values={'packs': str(self.packs)})
    def needs(self, action, names):
        from backend import importer_needs
        return importer_needs(self.settings, action, names)
    def test_an_add_needs_everything(self):
        self.assertEqual(self.needs('import', ['gon']), (True, True))
    def test_a_remove_compiles_nothing(self):
        make_pack(self.packs, 'kazumi'); make_pack(self.packs, 'reina'); make_pack(self.packs, 'gon')
        self.assertEqual(self.needs('remove', ['kazumi']), (False, True))
        self.assertEqual(self.needs('remove', ['kazumi', 'reina']), (False, True))
    def test_the_last_one_going_makes_nothing_again(self):
        make_pack(self.packs, 'kazumi')
        self.assertEqual(self.needs('remove', ['kazumi']), (False, False))
        make_pack(self.packs, 'gon', current=False)       # (an older importer's: the game does not load it)
        self.assertEqual(self.needs('remove', ['kazumi']), (False, False))
        self.assertEqual(self.needs('remove', ['gon']), (False, False))
    def test_finishing_makes_it_again(self):
        self.assertEqual(self.needs('shared', ['gon']), (False, True))
        make_pack(self.packs, 'gon'); make_pack(self.packs, 'reina')
        self.assertEqual(self.needs('shared', ['gon']), (False, True))
    def test_a_tekken8_pack_without_its_copy_needs_the_compiler(self):
        make_pack(self.packs, 'kazumi'); make_pack(self.packs, 'reina', source=False)
        self.assertEqual(self.needs('remove', ['kazumi']), (True, True))
        self.assertEqual(self.needs('shared', ['kazumi']), (True, True))
        self.assertEqual(self.needs('remove', ['reina']), (False, True), 'it goes: nothing is read of it')
    def test_a_tekken7_pack_without_its_copy_does_not(self):
        # (Tekken 7's files are read in Python)
        make_pack(self.packs, 'kazumi', source=False); make_pack(self.packs, 'gon')
        self.assertEqual(self.needs('remove', ['gon']), (False, True))
    def test_a_pack_put_back_first_counts(self):
        make_pack(self.packs, 'kazumi')
        (self.packs / '.rei.old').mkdir()                 # (a replacing stopped between its renames)
        self.assertEqual(self.needs('remove', ['kazumi']), (False, True))
    def test_when_it_cannot_tell_it_gets_everything(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self.needs('remove', ['nobody']), (True, True))
        self.assertIn('getting all of it', out.getvalue())
    def test_the_worker_asks_for_what_it_needs(self):
        from backend import worker, run_command
        make_pack(self.packs, 'kazumi'); make_pack(self.packs, 'gon')
        title = self.packs.parent / 'title'
        (title / 'code').mkdir(parents=True); (title / 'code/Tekken.rpx').touch()
        (title / 'content/hdd').mkdir(parents=True); (title / 'content/hdd/data000.ofs').touch()
        settings = Settings(self.packs.parent / 'build', self.packs.parent / 'settings.json', self.packs.parent)
        settings.values.update(title=str(title), packs=str(self.packs), install='', data=str(self.packs.parent / 'TTT2Ultimate'))
        for action, names, needs in (('remove', ['kazumi'], (False, True)), ('shared', ['gon'], (False, True)),
                                     ('import', ['gon'], (True, True))):
            with mock.patch('setup_game.ensure_importer') as tools, mock.patch('runpy.run_path') as run, \
                 mock.patch.dict(os.environ), mock.patch.object(sys, 'argv', sys.argv[:]), \
                 mock.patch.object(sys, 'path', sys.path[:]):
                worker(settings, action, names)
            self.assertEqual(tools.call_args.args, (settings, run_command, *needs), action)
            run.assert_called_once()


class FakeImporter:
    """A project folder whose importer and launcher.py are made-up scripts: they write the arguments they were given
    and print the lines a real one prints (the shared step's @progress among log lines)."""
    LINES = ['Making what the packs share for 2 fighters ...', '@step shared', '@progress 0 40', '  select screen',
             '@progress 17 40', '@progress 40 40', '@added gon', '@done']
    def __init__(self, test):
        temp = tempfile.TemporaryDirectory(); test.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        tools = self.root / 'tools/characters'; tools.mkdir(parents=True)
        self.argv = self.root / 'argv.json'
        (tools / 'import_character.py').write_text(
            'import json, sys\n'
            'open(%r, "w").write(json.dumps(sys.argv[1:]))\n'
            'for line in %r: print(line, flush=True)\n' % (str(self.argv), self.LINES))
        (tools / 'launcher.py').write_text('import json, sys\nprint(json.dumps({"argv": sys.argv[1:]}))\n')
        self.title = self.root / 'title'
        (self.title / 'code').mkdir(parents=True); (self.title / 'code/Tekken.rpx').touch()
        (self.title / 'content/hdd').mkdir(parents=True); (self.title / 'content/hdd/data000.ofs').touch()
        self.packs = self.root / 'TTT2Ultimate/characters'; self.packs.mkdir(parents=True)
        self.config = self.root / 'settings.json'
        write_json(self.config, {'title': str(self.title), 'packs': str(self.packs), 'install': '',
                                 'data': str(self.root / 'TTT2Ultimate'), 'saves': str(self.root / 'saves'),
                                 'tools': str(self.root / 'tools-windows')})
    def main(self, argv):
        """main.py run with `argv` (as the launcher program starts it), in this folder: (exit code, its lines)."""
        import main
        out = io.StringIO()
        with mock.patch('main.Settings', lambda build, config: Settings(build, config, self.root)), \
             mock.patch.object(sys, 'argv', ['main.py', *argv]), mock.patch('setup_game.ensure_importer'), \
             mock.patch.dict(os.environ), mock.patch.object(sys, 'path', sys.path[:]), contextlib.redirect_stdout(out):
            code = main.main()
        return code, out.getvalue().splitlines()
    def given(self):
        import json
        return json.loads(self.argv.read_text())


class LauncherArguments(unittest.TestCase):
    """Round 1's Windows path: the launcher program's arguments (launcher/model/model.cpp WindowsCommands, the same
    copies and look as LinuxCommands passes) reach the importer and launcher.py status, and the importer's lines of
    the shared step (its @progress) come out of the worker unchanged and in order."""
    COPIES = ['--tekken3', 'D:/ps1/Tekken 3 (Europe) (Track 1).bin', '--3ds', 'D:/3ds/Gon.3ds', '--look', '3ds']
    def worker_argv(self, fake, action, names, copies=True):
        # (WindowsCommands::worker_command: the copies only for import and shared)
        return ['--build-dir', str(fake.root / 'build'), '--config', str(fake.config), '--worker', action,
                '--cancel-file', str(fake.root / (action + '.cancel')), '--outfits', 'none',
                *(self.COPIES if copies else []), *names]
    def test_finishing_passes_the_copies_and_relays_the_shared_step(self):
        fake = FakeImporter(self)
        code, lines = fake.main(self.worker_argv(fake, 'shared', ['gon']))
        self.assertEqual(code, 0)
        self.assertEqual([l for l in lines if l in FakeImporter.LINES], FakeImporter.LINES)
        given = fake.given()
        self.assertEqual(given[0], 'gon')
        self.assertIn('--only-shared', given); self.assertIn('--progress', given); self.assertNotIn('--outfits', given)
        self.assertNotIn('--remove', given)
        for key, value in zip(self.COPIES[::2], self.COPIES[1::2]):
            self.assertEqual(given[given.index(key) + 1], value, key)
        self.assertEqual(given[given.index('--game') + 1], str(fake.title))
        self.assertEqual(given[given.index('--out') + 1], str(fake.packs))
    def test_an_add_passes_the_copies_and_the_look(self):
        fake = FakeImporter(self)
        argv = self.worker_argv(fake, 'import', ['gon'])
        argv[argv.index('--outfits') + 1] = 'gon'
        self.assertEqual(fake.main(argv)[0], 0)
        given = fake.given()
        self.assertEqual(given[given.index('--outfits') + 1], 'gon'); self.assertNotIn('--only-shared', given)
        for key, value in zip(self.COPIES[::2], self.COPIES[1::2]):
            self.assertEqual(given[given.index(key) + 1], value, key)
    def test_a_remove_passes_none(self):
        # (as on Linux: the remove's shared step reads no disc for packs that carry their copy)
        fake = FakeImporter(self)
        self.assertEqual(fake.main(self.worker_argv(fake, 'remove', ['gon'], copies=False))[0], 0)
        given = fake.given()
        self.assertEqual(given[0], 'gon'); self.assertIn('--remove', given)
        for key in ('--tekken3', '--3ds', '--look', '--only-shared', '--outfits'): self.assertNotIn(key, given)
    def test_status_gets_the_copies_and_the_look(self):
        # (WindowsCommands::status: main.py --query status and the copies)
        import json
        fake = FakeImporter(self)
        code, lines = fake.main(['--build-dir', str(fake.root / 'build'), '--config', str(fake.config), '--query',
                                 'status', *self.COPIES])
        self.assertEqual(code, 0)
        answer = json.loads(lines[-1])
        self.assertEqual(answer['argv'][0], 'status')
        self.assertEqual(answer['argv'][1:], self.COPIES)


class RunCommand(unittest.TestCase):
    """What the worker's programs say passed on: pip's and Ninja's progress as @progress (the launcher's bar moves
    while they download or build), and why one failed in an '@error' line (the task panel shows it)."""
    def run_script(self, script):
        from backend import run_command
        settings = SimpleNamespace(root=Path.cwd(), environment=lambda: dict(os.environ), values={}, save=lambda: None)
        out = io.StringIO()
        error = None
        with contextlib.redirect_stdout(out):
            try:
                run_command([sys.executable, '-c', script], settings)
            except Exception as e:
                error = e
        return out.getvalue().splitlines()[1:], error
    def prints(self, *lines, code=0):
        return 'import sys; [print(line, flush=True) for line in %r]; sys.exit(%d)' % (list(lines), code)
    def test_pips_progress_lines(self):
        lines, error = self.run_script(self.prints('Collecting numpy==2.3.4', 'Progress 0 of 12582912',
                                                   'Progress 6291456 of 12582912', 'Progress 12582912 of 12582912',
                                                   'Progress 0 of 0', 'Installing collected packages: numpy'))
        self.assertIsNone(error)
        self.assertEqual(lines, ['Collecting numpy==2.3.4', '@progress 0 12582912', '@progress 6291456 12582912',
                                 '@progress 12582912 12582912', 'Installing collected packages: numpy'])
    def test_ninjas_counts(self):
        lines, error = self.run_script(self.prints('[1/3] Building CXX object a.obj', '[2/3] Building CXX object b.obj',
                                                   '[3/3] Linking CXX executable game.exe'))
        self.assertIsNone(error)
        self.assertEqual(lines[:2], ['[1/3] Building CXX object a.obj', '@progress 1 3'])
        self.assertEqual(lines[-2:], ['[3/3] Linking CXX executable game.exe', '@progress 3 3'])
    def test_a_failure_says_why(self):
        # (PowerShell's throw: its message, then where it was thrown)
        lines, error = self.run_script(self.prints(
            '-- Configuring incomplete, errors occurred!', 'Runtime configure failed',
            "At C:\\TTT2\\tools\\build_windows_runtime.ps1:9 char:30",
            "+ if ($LASTEXITCODE -ne 0) { throw 'Runtime configure failed' }",
            '+                            ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~',
            '    + CategoryInfo          : OperationStopped: (Runtime configure failed:String) [], RuntimeException',
            '    + FullyQualifiedErrorId : Runtime configure failed', code=1))
        from backend import Said
        self.assertIsInstance(error, Said); self.assertIsInstance(error, RuntimeError)
        program = Path(sys.executable).name
        self.assertEqual(lines[-1], '@error %s stopped with code 1: Runtime configure failed' % program)
    def test_a_silent_failure(self):
        lines, error = self.run_script(self.prints(code=3))
        self.assertEqual(lines, ['@error %s stopped with code 3.' % Path(sys.executable).name])
    def test_a_build_error_is_named(self):
        lines, error = self.run_script(self.prints("C:/TTT2/a.cpp:1:2: error: use of undeclared identifier 'x'",
                                                   'ninja: build stopped: subcommand failed.', code=1))
        self.assertEqual(lines[-1], "@error Build error: C:/TTT2/a.cpp:1:2: error: use of undeclared identifier 'x'")
    def test_a_program_that_said_why_is_not_repeated(self):
        lines, error = self.run_script(self.prints('@error The disc is full.', code=1))
        self.assertEqual([l for l in lines if l.startswith('@error')], ['@error The disc is full.'])


class WorkerFailure(unittest.TestCase):
    """A worker that failed with an exception said no '@error': the task panel said only "It stopped with code 1
    (see Details)", the reason was in a traceback. It says the exception's words once, the traceback goes to the log."""
    def run_main(self, failure):
        import main
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        out, err = io.StringIO(), io.StringIO()
        argv = ['main.py', '--config', str(Path(temp.name) / 'settings.json'), '--worker', 'build']
        with mock.patch('main.worker', side_effect=failure), mock.patch.object(sys, 'argv', argv), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main.main()
        return code, out.getvalue().splitlines(), err.getvalue()
    def test_its_words(self):
        code, lines, log = self.run_main(ValueError('Select the Windows build tools folder in Paths first.'))
        self.assertEqual(code, 1)
        self.assertEqual(lines, ['@error Select the Windows build tools folder in Paths first.'])
        self.assertIn('Traceback', log)
    def test_a_file_it_could_not_use_is_named(self):
        code, lines, _ = self.run_main(PermissionError(13, 'Access is denied', 'C:/TTT2/local/windows-tools/x.dll'))
        self.assertEqual(lines, ['@error Access is denied: C:/TTT2/local/windows-tools/x.dll'])
    def test_said_once(self):
        from backend import Said
        code, lines, _ = self.run_main(Said('Task exited with code 1; see the log above.'))
        self.assertEqual((code, lines), (1, []))
        error = RuntimeError('Tekken 8 did not start within 120 s'); error.said = True
        self.assertEqual(self.run_main(error)[:2], (1, []))
    def test_cancel_is_no_failure(self):
        code, lines, _ = self.run_main(KeyboardInterrupt())
        self.assertEqual(code, 130)
        self.assertFalse([l for l in lines if l.startswith('@error')])


if __name__=='__main__':unittest.main()
