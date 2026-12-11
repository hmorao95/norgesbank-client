API reference
=============

Client
------

.. autoclass:: norgesbank.NorgesBank
   :members:
   :show-inheritance:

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
