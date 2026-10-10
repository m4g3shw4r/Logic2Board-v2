"""SI dimension vectors for dimensional analysis.

A dimension is a 7-tuple of integer exponents over SI base units:
    (M, L, T, I, Th, N, J)
    mass, length, time, current, temperature, amount, luminous intensity

Derived dimensions are composed by adding/subtracting exponents.
"""
from __future__ import annotations
from typing import NamedTuple


class Dim(NamedTuple):
    M: int = 0   # mass (kg)
    L: int = 0   # length (m)
    T: int = 0   # time (s)
    I: int = 0   # current (A)
    Th: int = 0  # temperature (K)
    N: int = 0   # amount (mol)
    J: int = 0   # luminous intensity (cd)

    def __mul__(self, other: "Dim") -> "Dim":
        return Dim(self.M + other.M, self.L + other.L, self.T + other.T,
                   self.I + other.I, self.Th + other.Th,
                   self.N + other.N, self.J + other.J)

    def __truediv__(self, other: "Dim") -> "Dim":
        return Dim(self.M - other.M, self.L - other.L, self.T - other.T,
                   self.I - other.I, self.Th - other.Th,
                   self.N - other.N, self.J - other.J)

    def __pow__(self, n: int) -> "Dim":
        return Dim(self.M * n, self.L * n, self.T * n, self.I * n,
                   self.Th * n, self.N * n, self.J * n)

    def is_dimensionless(self) -> bool:
        return self == DIMENSIONLESS

    def __str__(self) -> str:
        parts = []
        for name, exp in zip(("M", "L", "T", "I", "Th", "N", "J"), self):
            if exp:
                parts.append(f"{name}^{exp}")
        return "\u00b7".join(parts) if parts else "1"


DIMENSIONLESS = Dim()

# Base
MASS        = Dim(M=1)
LENGTH      = Dim(L=1)
TIME        = Dim(T=1)
CURRENT     = Dim(I=1)
TEMPERATURE = Dim(Th=1)
AMOUNT      = Dim(N=1)
LUMINOUS    = Dim(J=1)

# Derived
AREA        = LENGTH ** 2
VOLUME      = LENGTH ** 3
VELOCITY    = LENGTH / TIME
FREQUENCY   = TIME ** -1
FORCE       = MASS * LENGTH / (TIME ** 2)
ENERGY      = FORCE * LENGTH
POWER       = ENERGY / TIME
VOLTAGE     = POWER / CURRENT
RESISTANCE  = VOLTAGE / CURRENT
CONDUCTANCE = RESISTANCE ** -1
CAPACITANCE = CURRENT * TIME / VOLTAGE
INDUCTANCE  = VOLTAGE * TIME / CURRENT
CHARGE      = CURRENT * TIME
