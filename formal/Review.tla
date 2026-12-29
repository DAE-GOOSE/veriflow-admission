----------------------------- MODULE Review -----------------------------
EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS Requests, Reviewers, SkipFreshness
VARIABLES phase, base, votes, gate, log, retries
vars == <<phase, base, votes, gate, log, retries>>

Terminal == {"committed","rejected","stale","cancelled"}
Done == \A i \in Requests : phase[i] \in Terminal
Init ==
    /\ phase = [i \in Requests |-> "new"]
    /\ base = [i \in Requests |-> 0]
    /\ votes = [i \in Requests |-> {}]
    /\ gate \in [Requests -> BOOLEAN]
    /\ log = <<>>
    /\ retries = {}

Propose(i) ==
    /\ phase[i] = "new"
    /\ phase' = [phase EXCEPT ![i] = "pending"]
    /\ base' = [base EXCEPT ![i] = Len(log)]
    /\ UNCHANGED <<votes,gate,log,retries>>

Agree(i,r) ==
    /\ phase[i] = "pending"
    /\ r \notin votes[i]
    /\ votes' = [votes EXCEPT ![i] = @ \cup {r}]
    /\ phase' = [phase EXCEPT ![i] = IF votes'[i] = Reviewers
                                    THEN "ready" ELSE "pending"]
    /\ UNCHANGED <<base,gate,log,retries>>

Close(i,why) ==
    /\ phase' = [phase EXCEPT ![i] = why]
    /\ UNCHANGED <<base,votes,gate,log,retries>>

Veto(i,r) ==
    /\ phase[i] = "pending"
    /\ r \notin votes[i]
    /\ Close(i,"rejected")

Cancel(i) ==
    /\ phase[i] \in {"pending","ready"}
    /\ Close(i,"cancelled")

Finish(i) ==
    /\ phase[i] = "ready"
    /\ IF ~SkipFreshness /\ base[i] # Len(log)
       THEN Close(i,"stale")
       ELSE IF ~gate[i]
            THEN Close(i,"rejected")
            ELSE /\ phase' = [phase EXCEPT ![i] = "committed"]
                 /\ log' = Append(log,i)
                 /\ UNCHANGED <<base,votes,gate,retries>>

Retry(i) ==
    /\ phase[i] \in Terminal
    /\ i \notin retries
    /\ retries' = retries \cup {i}
    /\ UNCHANGED <<phase,base,votes,gate,log>>

Step == \E i \in Requests :
    \/ Propose(i)
    \/ \E r \in Reviewers : Agree(i,r) \/ Veto(i,r)
    \/ Finish(i)
    \/ Cancel(i)
    \/ Retry(i)

Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)

Typed ==
    /\ phase \in [Requests -> (Terminal \cup {"new","pending","ready"})]
    /\ base \in [Requests -> 0..Cardinality(Requests)]
    /\ votes \in [Requests -> SUBSET Reviewers]
    /\ gate \in [Requests -> BOOLEAN]
    /\ log \in Seq(Requests)
    /\ retries \subseteq Requests

Reviewed == \A i \in Requests :
    phase[i] \in {"ready","committed"} => votes[i] = Reviewers
Admitted == \A k \in 1..Len(log) : gate[log[k]]
Fresh == \A k \in 1..Len(log) : base[log[k]] = k-1
Atomic == {log[k] : k \in 1..Len(log)} = {i \in Requests : phase[i] = "committed"}
Unique == Len(log) = Cardinality({log[k] : k \in 1..Len(log)})
Terminates == <>Done
=============================================================================
