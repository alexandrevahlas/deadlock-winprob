# deadlock-winprob

A live win probability engine for Deadlock esports broadcasts. A model trained on match data from the deadlock-api Parquet dumps estimates, at any moment of a match, the probability that each team wins. It is evaluated on calibration as well as accuracy, so that a displayed 70% means the team wins about 70% of the time. During a broadcast the same feature code that was used for training reads the live event stream from the deadlock-api live-events server and updates the estimate as the match unfolds.
