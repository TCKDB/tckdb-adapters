`output.yml` is the output 1.4 document of a Q-Chem 6.1 ARC run (CH3OH + H <=> CH2OH + H2 at wb97x-d3/def2-tzvp, sp at
wb97m-v/def2-tzvpd), real writer output re-dumped by hand without its `cost_metrics` block. It records the input decks of
every job (`ess_input_options`, `conformer_input_options`, `irc_log_input_options`), which `tests/test_spin_treatment.py`
reads for the `spin_treatment` of each calculation: CH2OH, H and the transition state are doublets whose decks state
`UNRESTRICTED True`, and CH3OH and H2 are singlets whose decks state `UNRESTRICTED False`. ARC records no deck for a rotor
scan or for the coarse stage of an optimization.
