API reference
=============

Client
------

.. autoclass:: norgesbank.NorgesBank
   :members:
   :show-inheritance:
   :exclude-members: distribution, project_url, default_base_url,
      default_timeout, rate_limit, default_rate, throttle_key, retry_policy,
      logger, error_class, key_env, key_params, key_header, key_required,
      missing_key_message, response_encoding, default_cache_ttl,
      force_user_agent

.. autodata:: norgesbank.client.RATE_LIMIT
   :no-value:

Exceptions
----------

.. autoexception:: norgesbank.NorgesBankError
   :show-inheritance:

.. autoexception:: norgesbank.NorgesBankHTTPError
   :show-inheritance:

.. autoexception:: norgesbank.BotChallengeError
   :show-inheritance:

SDMX-CSV helpers
----------------

.. automodule:: norgesbank.sdmx_csv
   :members: paired_csv, long_frame, tidy_frame, SOURCE

Command line
------------

.. autofunction:: norgesbank.cli.main

.. autofunction:: norgesbank.cli.cli
