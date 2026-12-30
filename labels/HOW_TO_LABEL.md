# How to label the test companies

Fill in `my_labels.csv`. Spend about 5 minutes on each company. The AI has not judged any of
these 12 yet, and it will not until your labels are saved. That is what makes the test fair.

**Look at the same things the AI can see:** the homepage, the about or product page, the privacy
policy, and the careers page. Use only what you find there, and do not ask an AI tool.

**Ask:** is this company worth LH2's time, as a source of valuable private data or as a customer?

## Route
| Value | Meaning |
|---|---|
| `data_partner` | It holds private data LH2 could license |
| `buyer` | It builds AI and could buy data, environments or evaluations |
| `both` | Both are true |
| `none` | Neither is true |

LH2's data areas are code, company operations, medical, audio, and finance and legal.

## Verdict
| Value | Meaning |
|---|---|
| `strong_fit` | You would contact them this week |
| `partial_fit` | Worth a look, but something important is missing or doubtful |
| `not_fit` | You would not spend time on them |
| `insufficient_evidence` | The public pages do not tell you enough to decide |

If the only route is `data_partner` and licensability is 0 or 1, the verdict cannot be higher than
`partial_fit`. This is the same rule the pipeline follows.

## Licensability
| Score | Meaning |
|---|---|
| 0 | It clearly cannot license the data, or nothing suggests that it could |
| 1 | The data mostly belongs to its customers or patients |
| 2 | It probably owns useful data, with some limits |
| 3 | It clearly owns the data and is free to license it |

Go with your honest first judgment. Mark `low` when you are unsure, because those are the most
useful cases to discuss.
