# Shortened Arkane kinetics output.py: the layout of ARC's calcs/statmech/kinetics/output.py.
# Reaction 1 was computed (tables and a reverse fit), reaction 2 was supplied (no tables, no reverse fit).
#   ======= =========== =========== =========== ===============
#   Temp.   k (TST)     Tunneling   k (TST+T)   Units
#   ======= =========== =========== =========== ===============
#    3000 K   2.100e+12     1.02      2.142e+12 cm^3/(mol*s)
#     300 K   2.859e-05     10.4234   2.980e-04 cm^3/(mol*s)
#   ======= =========== =========== =========== ===============


#   ======= ============ =========== ============ ============= =========
#   Temp.    Kc (eq)        Units     k_rev (TST) k_rev (TST+T)   Units
#   ======= ============ =========== ============ ============= =========
#    3000 K   1.216e-01              9.738e+13     1.004e+14      cm^3/(mol*s)
#     300 K   2.453e-13              1.166e+08     1.215e+09      cm^3/(mol*s)
#   ======= ============ =========== ============ ============= =========


# k_rev (TST) = Arrhenius(A=(827.503,'cm^3/(mol*s)'), n=3.26528, Ea=(16.7931,'kJ/mol'), T0=(1,'K'), Tmin=(300,'K'), Tmax=(3000,'K'), comment="""Fitted to 50 data points; dA = *|/ 1.10565, dn = +|- 0.013082, dEa = +|- 0.100 kJ/mol""")
# k_rev (TST+T) = Arrhenius(A=(0.862654,'cm^3/(mol*s)'), n=4.09154, Ea=(5.91515,'kJ/mol'), T0=(1,'K'), Tmin=(300,'K'), Tmax=(3000,'K'), comment="""Fitted to 50 data points; dA = *|/ 1.35424, dn = +|- 0.0394969, dEa = +|- 0.200 kJ/mol""")

# kinetics fitted using the modified three-parameter Arrhenius equation k = A * (T/T0)^n * exp(-Ea/RT) 
kinetics(
    label = 'CHO + CH4 <=> CH2O + CH3',
    kinetics = Arrhenius(
        A = (0.204288, 'cm^3/(mol*s)'),
        n = 4.37949,
        Ea = (78.9012, 'kJ/mol'),
        T0 = (1, 'K'),
        Tmin = (300, 'K'),
        Tmax = (3000, 'K'),
        comment = 'Fitted to 50 data points; dA = *|/ 1.48466, dn = +|- 0.0514737, dEa = +|- 0.294364 kJ/mol',
    ),
)

# kinetics fitted using the modified three-parameter Arrhenius equation k = A * (T/T0)^n * exp(-Ea/RT) 
kinetics(
    label = 'OH + CH4 <=> H2O + CH3',
    kinetics = Arrhenius(
        A = (1.5e+06, 'cm^3/(mol*s)'),
        n = 2.1,
        Ea = (10.5, 'kJ/mol'),
        T0 = (1, 'K'),
        Tmin = (300, 'K'),
        Tmax = (3000, 'K'),
    ),
)
