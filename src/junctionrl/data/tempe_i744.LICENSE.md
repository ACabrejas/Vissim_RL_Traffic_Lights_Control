# Sim2Signal Tempe i744 data attribution

The `tempe_i744.net.xml` and `tempe_i744.rou.xml` files are unmodified copies of
the Sim2Signal Tempe i744 SUMO case at revision
`3d191f1a2b30b8dd8965544d9705895d64d210d5`. The Sim2Signal team at ASU's
DaRL Lab built the case from traffic signal data from ADOT and ASU, processed
with `utdf2gmns` by Xiangyong Luo and colleagues.
[Pinned source files](https://github.com/DaRL-LibSignal/Sim2Signal/tree/3d191f1a2b30b8dd8965544d9705895d64d210d5/data/raw_data/tempe/i744)
· [Source acknowledgements and data licences](https://github.com/DaRL-LibSignal/Sim2Signal/blob/3d191f1a2b30b8dd8965544d9705895d64d210d5/DATA_LICENSES.md)

The assets and their derived benchmark inputs are available under
[Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/),
with its [licence terms](https://creativecommons.org/licenses/by/4.0/legalcode).

When JunctionRL runs this case, it extracts a fixed window from the source
demand and subtracts its start time from each scheduled departure. The
JunctionRL controller uses four protected stages. It omits the permissive
south-to-west left turn from the north–south through stage and its clearance,
keeps that movement in its existing protected stage, and adds a two-second
all-red between stages. The upstream geometry is preserved.

Please cite the [Sim2Signal benchmark](https://github.com/DaRL-LibSignal/Sim2Signal)
and X. Luo, Y. Zhang, G. Xu, W. Li, R. Wang, and X. S. Zhou,
“Automating Traffic Microsimulation from SYNCHRO UTDF to SUMO,”
2025 Winter Simulation Conference, pp. 2320–2331.
[UTDF conversion project and citations](https://github.com/xyluo25/utdf2gmns#how-to-cite)
