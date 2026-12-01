# Bibliographic providers

| Provider | Client | Verification scope | Limitation |
|---|---|---|---|
| PubMed | E-utilities | Mocks and earlier minimal response check | Not certification of all downloads |
| Europe PMC | REST | Mocks and earlier minimal response check | Not certification of all full texts |
| Scopus | Search API | Mocks | Key/entitlement required; no live institutional validation |
| Embase | Elsevier API | Mocks | Entitlement differs from Scopus; no live institutional validation |
| Web of Science | Expanded API | Mocks | Starter is not equivalent; no live institutional validation |

Existing importers are retained; not every export variant has been validated.
No new bibliographic searches were performed for the clean-start release.
Online searches and retrieval are disabled in demonstration projects.
Credential persistence uses Windows DPAPI and is unavailable on macOS/Linux.

Official provider references: [NCBI](https://www.ncbi.nlm.nih.gov/books/NBK25501/),
[Europe PMC](https://europepmc.org/RestfulWebService),
[Elsevier](https://dev.elsevier.com/),
[Clarivate](https://developer.clarivate.com/apis/wos).
