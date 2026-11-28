"""O atalho ./ccf apresentacao chama o servidor da apresentacao."""
from types import SimpleNamespace

from ccf_cli import cli


def test_ccf_apresentacao_chama_o_servidor():
    chamadas = []
    executar = lambda cmd, **kw: chamadas.append(cmd) or SimpleNamespace(returncode=0)  # noqa: E731
    assert cli.main(["apresentacao", "--porta", "9000"], executar) == 0
    assert chamadas == [["poetry", "run", "python", "-m", "modulo_apresentacao.servidor", "--porta", "9000"]]
