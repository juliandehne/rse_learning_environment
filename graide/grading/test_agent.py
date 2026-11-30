import shutil
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.test import TestCase, override_settings

from . import agent, llm


def _tool(tools, name):
    return next(tool for tool in tools if tool.name == name)


class AgentToolTests(TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='graide-agent-'))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.outside = self.root.parent / f'{self.root.name}-outside.txt'
        self.outside.write_text('outside secret\n')
        self.addCleanup(self.outside.unlink, True)
        (self.root / 'README.md').write_text('answer 42\n')
        (self.root / 'src').mkdir()
        (self.root / 'src' / 'app.py').write_text('def solve():\n    return 42\n')
        (self.root / '.git').mkdir()
        (self.root / '.git' / 'config').write_text('secret token')
        (self.root / 'link').symlink_to('/etc/passwd')

    def test_list_directory_hides_git_and_symlinks(self):
        result = _tool(agent.make_tools(self.root), 'list_directory').run(rel_path='.')
        self.assertIn('README.md', result)
        self.assertIn('src/', result)
        self.assertNotIn('.git', result)
        self.assertNotIn('link', result)

    def test_read_file_blocks_escape_and_git(self):
        read = _tool(agent.make_tools(self.root), 'read_file')
        self.assertIn('Path escapes repository root', read.run(rel_path='../outside.txt'))
        self.assertIn('not available', read.run(rel_path='.git/config'))

    @override_settings(GRAIDE_MAX_CODE_CHARS=100)
    def test_read_file_truncates(self):
        (self.root / 'big.txt').write_text('x' * 1000)
        result = _tool(agent.make_tools(self.root), 'read_file').run(rel_path='big.txt')
        self.assertIn('[truncated]', result)
        self.assertLessEqual(len(result), 120)

    @override_settings(GRAIDE_MAX_CONTEXT_CHARS=200)
    def test_grep_skips_git_and_symlinks(self):
        result = _tool(agent.make_tools(self.root), 'grep').run(pattern='secret|answer')
        self.assertIn('README.md:1', result)
        self.assertNotIn('.git', result)
        self.assertLessEqual(len(result), 200)

    @override_settings(GIT_EXECUTABLE='git-fake', GIT_COMMAND_TIMEOUT=7)
    def test_git_log_uses_configured_command(self):
        completed = SimpleNamespace(stdout='abc first\n', stderr='', returncode=0)
        with mock.patch('grading.agent.subprocess.run', return_value=completed) as run:
            result = _tool(agent.make_tools(self.root), 'git_log').run(limit=20)
        run.assert_called_once_with(
            ['git-fake', '-C', str(self.root), 'log', '--oneline', '-n', '20'],
            capture_output=True, text=True, timeout=7, check=True)
        self.assertEqual(result, 'abc first')

    def test_git_log_reports_failure(self):
        error = subprocess.CalledProcessError(1, ['git'], stderr='fatal: no commits')
        with mock.patch('grading.agent.subprocess.run', side_effect=error):
            result = _tool(agent.make_tools(self.root), 'git_log').run()
        self.assertIn('git log failed: fatal: no commits', result)


class AgentBackendTests(TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='graide-agent-backend-'))
        self.addCleanup(shutil.rmtree, self.root, True)

    @override_settings(OLLAMA_URL='http://127.0.0.1:11434/', OLLAMA_MODEL='qwen2.5:7b-instruct',
                       OLLAMA_TIMEOUT=42, OLLAMA_NUM_CTX=4096, GRAIDE_AGENT_MAX_ITER=9)
    def test_backend_uses_ollama_openai_endpoint_and_returns_grade(self):
        pydantic = agent.RepositoryGrade(score=8.5, justification='README.md shows the answer')
        result = SimpleNamespace(pydantic=pydantic, raw='{"score": 8.5, "justification": "evidence"}')
        with mock.patch('grading.agent.LLM') as llm_cls, \
                mock.patch('grading.agent.Agent') as agent_cls, \
                mock.patch('grading.agent.Task') as task_cls, \
                mock.patch('grading.agent.Crew') as crew_cls:
            crew_cls.return_value.kickoff.return_value = result
            grade = agent.backend(aspect='Quality', llm_prompt='Look at docs', repo_path=self.root,
                                  model='ollama/qwen2.5:7b-instruct')

        llm_cls.assert_called_once_with(
            model='qwen2.5:7b-instruct', custom_openai=True,
            base_url='http://127.0.0.1:11434/v1', api_key='ollama',
            timeout=42, temperature=0, context_window_size=4096, max_tokens=1024)
        self.assertEqual(agent_cls.call_args.kwargs['max_iter'], 9)
        self.assertEqual([tool.name for tool in agent_cls.call_args.kwargs['tools']],
                         ['list_directory', 'read_file', 'grep', 'git_log'])
        self.assertIs(task_cls.call_args.kwargs['output_pydantic'], agent.RepositoryGrade)
        self.assertIs(crew_cls.call_args.kwargs['process'], agent.Process.sequential)
        self.assertEqual(grade['score'], Decimal('8.5'))
        self.assertEqual(grade['justification'], 'README.md shows the answer')
        self.assertEqual(grade['raw'], result.raw)

    def test_backend_falls_back_to_raw_json(self):
        result = SimpleNamespace(pydantic=None, raw='{"score": 6, "justification": "ok"}')
        with mock.patch('grading.agent.LLM'), \
                mock.patch('grading.agent.Agent'), \
                mock.patch('grading.agent.Task'), \
                mock.patch('grading.agent.Crew') as crew_cls:
            crew_cls.return_value.kickoff.return_value = result
            grade = agent.backend(aspect='Quality', llm_prompt='', repo_path=self.root, model='m:1b')
        self.assertEqual(grade['score'], Decimal('6.0'))
        self.assertEqual(grade['justification'], 'ok')
        self.assertEqual(grade['raw'], result.raw)

    def test_backend_wraps_crew_failure(self):
        with mock.patch('grading.agent.LLM'), \
                mock.patch('grading.agent.Agent'), \
                mock.patch('grading.agent.Task'), \
                mock.patch('grading.agent.Crew') as crew_cls:
            crew_cls.return_value.kickoff.side_effect = RuntimeError('boom')
            with self.assertRaisesMessage(llm.LLMError, 'Repository agent failed: boom'):
                agent.backend(aspect='Quality', llm_prompt='', repo_path=self.root, model='m:1b')
