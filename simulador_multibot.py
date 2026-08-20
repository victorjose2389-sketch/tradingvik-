"""
Sistema Simulador MultiBot — Trading Automatizado
Capital: 10 USDT | TP: +30% | SL: -50% | Max 4 slots concurrentes
"""

import random
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Estado(Enum):
    APAGADO = "Apagado"
    ENCENDIDO = "Encendido"


class Direccion(Enum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass
class Estrategia:
    nombre: str
    probabilidad_senal: float  # 0.0 - 1.0

    def generar_senal(self) -> Optional[Direccion]:
        if random.random() < self.probabilidad_senal:
            return random.choice([Direccion.BUY, Direccion.SELL])
        return None


ESTRATEGIAS_DISPONIBLES = [
    Estrategia("Momentum Scalp", 0.25),
    Estrategia("RSI Reversal", 0.20),
    Estrategia("VWAP Bounce", 0.18),
    Estrategia("Breakout Trap", 0.22),
    Estrategia("EMA Cross 9/21", 0.24),
    Estrategia("MACD Cross", 0.19),
    Estrategia("BB Squeeze", 0.21),
    Estrategia("Order Block", 0.17),
    Estrategia("Fair Value Gap", 0.16),
    Estrategia("Liquidity Sweep", 0.23),
]


@dataclass
class Posicion:
    id: int
    estrategia: str
    direccion: Direccion
    capital_asignado: float
    precio_entrada: float
    tp_pct: float = 0.30
    sl_pct: float = -0.50
    pnl_actual: float = 0.0
    abierta: bool = True

    @property
    def pnl_porcentual(self) -> float:
        if self.capital_asignado == 0:
            return 0.0
        return self.pnl_actual / self.capital_asignado

    def tick(self, precio_actual: float) -> Optional[str]:
        if not self.abierta:
            return None
        diff_pct = (precio_actual - self.precio_entrada) / self.precio_entrada
        if self.direccion == Direccion.SELL:
            diff_pct = -diff_pct
        self.pnl_actual = self.capital_asignado * diff_pct
        if self.pnl_porcentual >= self.tp_pct:
            self.abierta = False
            return "TP"
        if self.pnl_porcentual <= self.sl_pct:
            self.abierta = False
            return "SL"
        return None


class SistemaSimuladorMultibot:
    MAX_SLOTS = 4
    CAPITAL_INICIAL = 10.0
    TP_PCT = 0.30
    SL_PCT = -0.50

    def __init__(self):
        self.estado: Estado = Estado.APAGADO
        self.capital_disponible: float = self.CAPITAL_INICIAL
        self.capital_bloqueado: float = 0.0
        self.pnl_acumulado: float = 0.0
        self.posiciones_abiertas: list[Posicion] = []
        self.historial: list[dict] = []
        self.contador_ids: int = 0
        self.precio_actual: float = 100.0  # precio simulado
        self.hilo: Optional[threading.Thread] = None
        self.corriendo: bool = False
        self._senal_actual: Optional[dict] = None

    # ─── Control de estado ────────────────────────────────────────

    def boton_iniciar(self):
        if self.estado == Estado.ENCENDIDO:
            print("[!] El sistema ya está encendido.")
            return
        self.estado = Estado.ENCENDIDO
        self.corriendo = True
        print(f"\n{'='*50}")
        print(f"  SISTEMA ENCENDIDO — Capital: ${self.capital_disponible:.2f}")
        print(f"{'='*50}")
        self.hilo = threading.Thread(target=self._bucle_principal, daemon=True)
        self.hilo.start()

    def boton_stop(self):
        if self.estado == Estado.APAGADO:
            print("[!] El sistema ya está apagado.")
            return
        print(f"\n{'='*50}")
        print("  APAGANDO SISTEMA — Cerrando todas las posiciones...")
        self.corriendo = False
        self._cerrar_todas_las_posiciones()
        self.estado = Estado.APAGADO
        total = self.capital_disponible + self.pnl_acumulado
        print(f"  Capital final: ${total:.4f} | PnL total: ${self.pnl_acumulado:.4f}")
        print(f"{'='*50}\n")

    # ─── Lógica principal ─────────────────────────────────────────

    def _bucle_principal(self):
        while self.corriendo and self.estado == Estado.ENCENDIDO:
            self._simular_precio()
            self._actualizar_posiciones()
            self._buscar_senales()
            time.sleep(0.5)

    def _simular_precio(self):
        delta = self.precio_actual * random.uniform(-0.02, 0.02)
        self.precio_actual += delta
        self.precio_actual = max(self.precio_actual, 0.01)

    def _actualizar_posiciones(self):
        for pos in self.posiciones_abiertas[:]:
            resultado = pos.tick(self.precio_actual)
            if resultado:
                self._cerrar_posicion(pos, resultado)

    def _buscar_senales(self):
        slots_libres = self.MAX_SLOTS - len(self.posiciones_abiertas)
        if slots_libres <= 0:
            return
        if self.capital_disponible < 0.50:
            return

        senales_activas: list[tuple[Estrategia, Direccion]] = []
        for est in ESTRATEGIAS_DISPONIBLES:
            senal = est.generar_senal()
            if senal:
                senales_activas.append((est, senal))
                if len(senales_activas) >= slots_libres:
                    break

        if not senales_activas:
            return

        capital_por_senal = self.capital_disponible / len(senales_activas)

        for est, direccion in senales_activas:
            capital_por_senal = min(capital_por_senal, self.capital_disponible)
            if capital_por_senal < 0.10:
                break
            self._abrir_posicion(est, direccion, capital_por_senal)

    # ─── Gestión de posiciones ────────────────────────────────────

    def _abrir_posicion(self, est: Estrategia, direccion: Direccion, capital: float):
        self.contador_ids += 1
        pos = Posicion(
            id=self.contador_ids,
            estrategia=est.nombre,
            direccion=direccion,
            capital_asignado=capital,
            precio_entrada=self.precio_actual,
        )
        self.posiciones_abiertas.append(pos)
        self.capital_disponible -= capital
        self.capital_bloqueado += capital
        print(
            f"  [ABRIR] #{pos.id} {est.nombre:20s} {direccion.value:4s} "
            f"${capital:.4f} @ ${self.precio_actual:.4f} "
            f"TP:${self.precio_actual*(1+self.TP_PCT):.4f} "
            f"SL:${self.precio_actual*(1+self.SL_PCT):.4f}"
        )

    def _cerrar_posicion(self, pos: Posicion, razon: str):
        pnl = pos.pnl_actual
        self.pnl_acumulado += pnl
        self.capital_disponible += pos.capital_asignado + pnl
        self.capital_bloqueado -= pos.capital_asignado
        self.posiciones_abiertas.remove(pos)
        self.historial.append({
            "id": pos.id, "estrategia": pos.estrategia,
            "direccion": pos.direccion.value,
            "capital": pos.capital_asignado, "pnl": pnl,
            "pnl_pct": pos.pnl_porcentual, "razon": razon,
        })
        signo = "+" if pnl >= 0 else ""
        print(
            f"  [CERRAR] #{pos.id} {pos.estrategia:20s} {razon:3s} "
            f"PnL: {signo}${pnl:.4f} ({signo}{pos.pnl_porcentual*100:.2f}%) "
            f"Capital disp: ${self.capital_disponible:.4f}"
        )

    def _cerrar_todas_las_posiciones(self):
        for pos in self.posiciones_abiertas[:]:
            self._cerrar_posicion(pos, "STOP")

    # ─── Reportes ─────────────────────────────────────────────────

    def resumen(self) -> dict:
        total_trades = len(self.historial)
        winners = len([t for t in self.historial if t["pnl"] > 0])
        return {
            "estado": self.estado.value,
            "capital_inicial": self.CAPITAL_INICIAL,
            "capital_disponible": round(self.capital_disponible, 4),
            "capital_bloqueado": round(self.capital_bloqueado, 4),
            "total_equity": round(self.capital_disponible + self.capital_bloqueado, 4),
            "pnl_acumulado": round(self.pnl_acumulado, 4),
            "posiciones_abiertas": len(self.posiciones_abiertas),
            "total_trades": total_trades,
            "wins": winners,
            "win_rate": round((winners / total_trades * 100), 1) if total_trades > 0 else 0.0,
        }

    def mostrar_estado(self):
        r = self.resumen()
        print(f"\n{'─'*50}")
        print(f"  ESTADO: {r['estado']}")
        print(f"  Equity: ${r['total_equity']} | Disp: ${r['capital_disponible']} "
              f"| Bloq: ${r['capital_bloqueado']}")
        print(f"  PnL: ${r['pnl_acumulado']} | Trades: {r['total_trades']} "
              f"({r['wins']}W / {r['total_trades']-r['wins']}L) WR: {r['win_rate']}%")
        if self.posiciones_abiertas:
            print(f"  Posiciones activas ({len(self.posiciones_abiertas)}/{self.MAX_SLOTS} slots):")
            for p in self.posiciones_abiertas:
                signo = "+" if p.pnl_actual >= 0 else ""
                print(f"    #{p.id} {p.estrategia:20s} {p.direccion.value:4s} "
                      f"${p.capital_asignado:.4f} PnL: {signo}${p.pnl_actual:.4f} "
                      f"({signo}{p.pnl_porcentual*100:.2f}%)")
        print(f"{'─'*50}")


if __name__ == "__main__":
    import sys

    sistema = SistemaSimuladorMultibot()
    print("\n  SISTEMA SIMULADOR MULTIBOT — CAPITAL $10")
    print("  Comandos: iniciar | stop | estado | salir")

    while True:
        try:
            comando = input("\n> ").strip().lower()
            if comando == "iniciar":
                sistema.boton_iniciar()
            elif comando == "stop":
                sistema.boton_stop()
            elif comando == "estado":
                sistema.mostrar_estado()
            elif comando in ("salir", "exit", "q"):
                if sistema.estado == Estado.ENCENDIDO:
                    sistema.boton_stop()
                print("  Saliendo...")
                break
            else:
                print("  Comandos: iniciar | stop | estado | salir")
        except KeyboardInterrupt:
            if sistema.estado == Estado.ENCENDIDO:
                sistema.boton_stop()
            print("\n  Saliendo...")
            break
