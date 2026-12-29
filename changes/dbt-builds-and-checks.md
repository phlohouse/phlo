### Fixed
- phlo-dbt: a dbt test with `severity: warn` no longer stops a load when it fails
- phlo-dbt: an ephemeral model no longer makes its run fail
- phlo-dbt: each version of a versioned model is its own asset, named like `customers_v2`; two versions no longer share one
- phlo-dbt: a model whose name is also a folder, a project or a versioned model builds alone, not together with everything
  under that name
- phlo-dbt: a full rebuild of one table also works on DBOS and Airflow, and in a run with other models; it was ignored there
  and the old rows stayed
- phlo-dbt: a model waits for the seed that its relationship test reads, so the first run on a new lakehouse no longer fails
- phlo-dbt: a test that reads several models runs after the last of them is built
- phlo-dbt: a seed whose table is gone is loaded again, even when its file did not change
- phlo-dbt: a build that failed because another one created the same schema at that moment runs once more
- phlo-dbt: two dbt builds in one run both keep their manifest and results as evidence
- phlo-dbt: a new file in a custom model, seed, macro or test folder, or a change to `dependencies.yml`, is noticed
- phlo-dbt: when dbt cannot read a project or a build fails, the error says what dbt said
