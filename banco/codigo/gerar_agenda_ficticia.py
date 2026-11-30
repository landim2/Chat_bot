"""
gerar_agenda_ficticia.py - Preenche a agenda do banco de demonstração (passado e próximos meses).

    python -m banco.codigo.gerar_agenda_ficticia

- Passado: cada atendimento do banco ganha o horário em que foi marcado (status "realizado" = veio).
- Faltas e desmarcações com um padrão realista (para o modelo de previsão de falta ter o que aprender):
  faltam mais as clientes novas, quem marcou com muita antecedência, quem já faltou antes e quem marcou
  na segunda ou no sábado.
- Futuro: a próxima visita de cada cliente ativa, pelo ritmo dela, até ~2 meses à frente.
- Dois horários de ontem ficam "sem resposta" (para a seção "Ficaram sem resposta" da Agenda).

Não mexe em vendas, estoque nem dinheiro: só na tabela agendamentos (que é apagada e refeita).
Usa um sorteio fixo (os mesmos dados a cada vez).
"""
import random
import sqlite3
from datetime import date, timedelta
from statistics import median

from banco.codigo.banco_de_dados import CAMINHO_DEMO, conectar, criar_banco

HOJE_DEMO = date(2026, 9, 23)
HORARIOS = [f"{h:02d}:{m:02d}" for h in range(9, 19) for m in (0, 30) if not (h == 12)]   # 9h às 18h30, sem almoço


def _chance_de_faltar(visitas_antes, faltas_antes, antecedencia, dia_semana):
    """O padrão por trás das faltas (o que um modelo de ML deveria conseguir aprender)."""
    p = 0.06
    if visitas_antes <= 1:
        p += 0.10                      # cliente nova falta mais
    if antecedencia >= 14:
        p += 0.08                      # marcou com muita antecedência
    if faltas_antes:
        p += 0.12 * min(faltas_antes, 2)
    if dia_semana in (0, 5):
        p += 0.05                      # segunda e sábado
    return min(p, 0.6)


def gerar_agenda(conexao, hoje=HOJE_DEMO, semente=7):
    rnd = random.Random(semente)
    c = conexao
    c.execute("DELETE FROM agendamentos")
    ocupado = set()

    def horario_livre(dia, preferido=None):
        opcoes = [preferido] if preferido else []
        opcoes += rnd.sample(HORARIOS, len(HORARIOS))
        for h in opcoes:
            if h and (dia, h) not in ocupado:
                ocupado.add((dia, h))
                return h
        return None

    def inserir(cliente_id, proc_id, dia, hora, status, criado, venda_id=None):
        c.execute("INSERT INTO agendamentos (cliente_id, procedimento_id, data, hora, status, venda_id, criado_em) "
                  "VALUES (?, ?, ?, ?, ?, ?, ?)", (cliente_id, proc_id, dia.isoformat(), hora, status, venda_id,
                                                   criado.isoformat()))

    vendas = c.execute("SELECT id, cliente_id, procedimento_id, data FROM vendas WHERE cliente_id IS NOT NULL "
                       "ORDER BY data, id").fetchall()
    historico = {}                      # cliente -> {"visitas": n, "faltas": n, "datas": [...]}
    for vid, cli, proc, dia_iso in vendas:
        dia = date.fromisoformat(dia_iso)
        h = historico.setdefault(cli, {"visitas": 0, "faltas": 0, "datas": []})
        antecedencia = rnd.choice([0, 1, 2, 3, 5, 7, 7, 10, 14, 21])
        # antes deste atendimento, às vezes houve um horário que ela faltou ou desmarcou
        dia_antes = dia - timedelta(days=rnd.randint(3, 12))
        if dia_antes < hoje and dia_antes.weekday() != 6:
            if rnd.random() < _chance_de_faltar(h["visitas"], h["faltas"], antecedencia, dia_antes.weekday()):
                hora = horario_livre(dia_antes.isoformat())
                if hora:
                    inserir(cli, proc, dia_antes, hora, "faltou", dia_antes - timedelta(days=antecedencia))
                    h["faltas"] += 1
            elif rnd.random() < 0.05:
                hora = horario_livre(dia_antes.isoformat())
                if hora:
                    inserir(cli, proc, dia_antes, hora, "cancelado", dia_antes - timedelta(days=antecedencia))
        # o horário do atendimento que aconteceu
        hora = horario_livre(dia_iso)
        inserir(cli, proc, dia, hora, "realizado", dia - timedelta(days=antecedencia), vid)
        h["visitas"] += 1
        h["datas"].append(dia)

    # futuro: a próxima visita de cada cliente ativa, pelo ritmo dela (até ~2 meses)
    limite = hoje + timedelta(days=65)
    for cli, h in historico.items():
        datas = sorted(h["datas"])
        ultima = datas[-1]
        if (hoje - ultima).days > 150:
            continue                                         # sumida: não tem horário marcado
        intervalos = [(b - a).days for a, b in zip(datas, datas[1:]) if (b - a).days > 0]
        ritmo = int(median(intervalos)) if intervalos else 35
        ritmo = max(ritmo, 14)
        proc = c.execute("SELECT procedimento_id FROM vendas WHERE cliente_id = ? ORDER BY data DESC LIMIT 1",
                         (cli,)).fetchone()[0]
        proxima = ultima + timedelta(days=ritmo)
        while proxima <= hoje:
            proxima += timedelta(days=ritmo)
        while proxima <= limite:
            dia = proxima + timedelta(days=rnd.randint(-2, 2))
            if dia.weekday() == 6:
                dia += timedelta(days=1)
            if dia > hoje:
                hora = horario_livre(dia.isoformat())
                if hora:
                    inserir(cli, proc, dia, hora, "agendado", hoje - timedelta(days=rnd.randint(0, 10)))
            proxima += timedelta(days=ritmo)

    # hoje: dois horários ainda por vir (a dona vê no resumo do dia)
    ativos = [cli for cli, h in historico.items() if (hoje - max(h["datas"])).days <= 60]
    for cli, hora in zip(rnd.sample(ativos, 2), ("15:00", "17:30")):
        if (hoje.isoformat(), hora) not in ocupado:
            ocupado.add((hoje.isoformat(), hora))
            proc = c.execute("SELECT procedimento_id FROM vendas WHERE cliente_id = ? ORDER BY data DESC LIMIT 1",
                             (cli,)).fetchone()[0]
            inserir(cli, proc, hoje, hora, "agendado", hoje - timedelta(days=4))
    # ontem: dois horários sem resposta (veio ou faltou?)
    ontem = hoje - timedelta(days=1)
    for cli in rnd.sample(ativos, 2):
        hora = horario_livre(ontem.isoformat())
        proc = c.execute("SELECT procedimento_id FROM vendas WHERE cliente_id = ? ORDER BY data DESC LIMIT 1",
                         (cli,)).fetchone()[0]
        inserir(cli, proc, ontem, hora, "agendado", ontem - timedelta(days=6))
    c.commit()


def resumo(conexao, hoje=HOJE_DEMO):
    c = conexao
    print("Agenda de demonstração:")
    for status, n in c.execute("SELECT status, COUNT(*) FROM agendamentos GROUP BY status ORDER BY 2 DESC"):
        print(f"  {status:<10} {n}")
    passados = c.execute("SELECT COUNT(*), SUM(status = 'faltou') FROM agendamentos WHERE data < ? "
                         "AND status IN ('realizado', 'faltou')", (hoje.isoformat(),)).fetchone()
    print(f"  taxa de falta no passado: {passados[1] / passados[0]:.1%}")
    meses = c.execute("SELECT substr(data, 1, 7), COUNT(*) FROM agendamentos WHERE data > ? GROUP BY 1",
                      (hoje.isoformat(),)).fetchall()
    print("  próximos meses:", ", ".join(f"{m[0]}: {m[1]}" for m in meses))


def main():
    conexao = conectar(CAMINHO_DEMO)
    criar_banco(conexao)
    gerar_agenda(conexao)
    resumo(conexao)


if __name__ == "__main__":
    main()
