# Adapters

An adapter reads the output of one tool and turns it into TCKDB upload payloads. Each
adapter is its own package. A producer adapter, such as ARC's or MESS's, is built on the shared
[core](../core/index.md). The CHEMKIN and QCSchema adapters read a file format and use
`tckdb-client` directly. The MESS adapter reads MESS and VaReCoF files, checks a depositor's map against them and the Gaussian logs, builds the computed-reaction bundle of a barrierless rate (VRC-TST, phase space theory or a variational scan) and uploads it with `tckdb-mess-upload`.

| Adapter | Package |
|---|---|
| [ARC](arc/index.md) | `tckdb-arc` |
| [CHEMKIN](chemkin/index.md) | `tckdb-chemkin` |
| [MESS](mess/index.md) | `tckdb-mess` |
| [QCSchema](qcschema/index.md) | `tckdb-qcschema` |

To add an adapter, see [Writing an adapter](../writing_an_adapter.md).
