"""
dali_multi.py — Per-address DALI control for TWO drivers on ONE 753-647.

  DALI short addr 0 = Philips Xitanium 60W        (Zone 1)
  DALI short addr 1 = Helvar LL1-1x40-E-DA-350-700 (Zone 2)

This requires the 753-647 to run in FULL DALI MASTER mode (not Easy Mode).
Easy Mode broadcasts to the whole bus and CANNOT address drivers separately.

Async to match dali_controller.py / app.py (uses AsyncModbusTcpClient).

>>> VERIFY THESE FROM WBM  <<<
Open WBM -> I/O config, read the DALI module's command-word offset in the
Modbus process image, and set REG_CMD / REG_TRIG below. The defaults are the
common mapping for the DALI module as first analog-out; yours may differ.
Then adjust encode_dapc() if your module uses a different telegram format.
"""

import os
import asyncio
import logging
from pymodbus.client import AsyncModbusTcpClient

log = logging.getLogger("dali_multi")

PLC_IP = os.environ.get("PLC_HOST", "127.0.0.1")     # same PLC as dali_controller.py
PLC_PORT = 502

# ---- WBM-dependent register map (VERIFY) --------------------------
REG_CMD  = 0x0210     # command word: [addr_byte][data_byte]
REG_TRIG = 0x0211     # strobe word to latch the command
# ------------------------------------------------------------------


def pct_to_dali(pct: int) -> int:
    """0..100 % -> 0..254 DALI arc power level."""
    pct = max(0, min(100, pct))
    return round(pct / 100 * 254)


def encode_dapc(short_addr: int, level: int) -> int:
    """DAPC (Direct Arc Power Control) telegram as one 16-bit word.
       address byte = (short_addr << 1) | 0   (bit0=0 -> set level)
       data byte    = level 0..254
    """
    addr_byte = (short_addr << 1) & 0xFE
    return ((addr_byte & 0xFF) << 8) | (level & 0xFF)


class DaliMulti:
    def __init__(self, ip: str = PLC_IP, port: int = PLC_PORT):
        self.ip, self.port = ip, port
        self.client: AsyncModbusTcpClient | None = None
        self.connected = False
        self.simulated = False         # True when running without PLC
        self.level = {0: 0, 1: 0}     # last commanded % per address

    async def connect(self) -> bool:
        if os.environ.get("DALI_SIMULATION", "true").lower() != "false":
            self.simulated = self.connected = True
            return True
        try:
            self.client = AsyncModbusTcpClient(host=self.ip, port=self.port)
            await self.client.connect()
            self.connected = self.client.connected
            if self.connected:
                log.info(f"DaliMulti connected to {self.ip}")
            return self.connected
        except Exception as e:
            log.error(f"DaliMulti connect failed: {e}")
            # ── Simulation fallback ──────────────────────────────────
            log.warning("★ DaliMulti PLC unreachable — SIMULATION mode")
            self.simulated = True
            self.connected = True
            return True

    async def disconnect(self):
        if self.simulated:
            log.info("[SIM] DaliMulti disconnected (simulation)")
            self.connected = False
            return
        if self.client:
            try:
                self.client.close()
            except Exception:
                pass
        self.connected = False

    async def _write(self, reg: int, value: int) -> bool:
        if self.simulated:
            log.debug(f"[SIM] DaliMulti write reg=0x{reg:04X} val=0x{value:04X}")
            return True
        if not self.client or not self.connected:
            return False
        try:
            r = await self.client.write_register(address=reg, value=value & 0xFFFF)
            return not r.isError()
        except Exception as e:
            log.error(f"DaliMulti write error: {e}")
            self.connected = False
            return False

    async def set_level(self, short_addr: int, pct: int):
        """Set one driver (by DALI short address) to a % level."""
        level = pct_to_dali(pct)
        cmd = encode_dapc(short_addr, level)
        await self._write(REG_CMD, cmd)
        await self._write(REG_TRIG, 1)      # strobe latch
        await asyncio.sleep(0.02)
        await self._write(REG_TRIG, 0)
        self.level[short_addr] = pct
        log.info(f"addr {short_addr} -> {pct}% (dali {level})")
        return level

    async def on(self, addr):  await self.set_level(addr, 100)
    async def off(self, addr): await self.set_level(addr, 0)


# manual test:  python dali_multi.py
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s: %(message)s")

    async def test():
        d = DaliMulti()
        if not await d.connect():
            print("Cannot reach PLC at", PLC_IP)
            return
        print("Cycling both drivers...")
        for addr, name in [(0, "Xitanium"), (1, "Helvar")]:
            print(f"{name} addr {addr} ON");  await d.on(addr);  await asyncio.sleep(1.5)
            print(f"{name} addr {addr} 50%"); await d.set_level(addr, 50); await asyncio.sleep(1.5)
            print(f"{name} addr {addr} OFF"); await d.off(addr); await asyncio.sleep(1)
        await d.disconnect()

    asyncio.run(test())
