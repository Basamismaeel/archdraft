"""Reference models: published component diagrams, hand-written as ArchDraft C4 models.

- `banking_model()`: the "Internet Banking System" API Application from c4model.com
  (https://c4model.com/diagrams/component), with its System Context and Containers.
- `online_store_model()`: the "Online Store" example of the GeeksforGeeks article on UML
  component diagrams (https://www.geeksforgeeks.org/software-engineering/component-based-diagram/).

They are drawn with the same renderer as generated runs, so a run for `samples/internet_banking.txt`
or `samples/online_store.txt` can be compared with the published answer. The unit tests use them
too.
"""

from archdraft.schema import C4Model

BANKING_REQUIREMENTS = """\
FR-01: Customers can view their account balances.
FR-02: Customers can make payments.
FR-03: Customers sign in with a username and password.
FR-04: Customers can reset a forgotten password by e-mail.
NFR-01: Core banking data stays in the existing mainframe banking system.
"""


def _rel(
    rid: str,
    source: str,
    target: str,
    description: str,
    technology: str | None,
    operation: str = "calls",
    interface: str | None = None,
    satisfies: list[str] | None = None,
) -> dict:
    return {
        "id": rid,
        "source": source,
        "target": target,
        "description": description,
        "technology": technology,
        "operation": operation,
        "interface_id": interface,
        "satisfies": satisfies or ["FR-01"],
    }


def _comp(
    cid: str,
    name: str,
    technology: str,
    description: str,
    iface: tuple[str, str],
    satisfies: list[str],
) -> dict:
    return {
        "id": cid,
        "container_id": "api",
        "name": name,
        "technology": technology,
        "description": description,
        "satisfies": satisfies,
        "provides": [{"id": iface[0], "name": iface[1], "operations": ["handle(request)"]}],
    }


def banking_model() -> C4Model:
    return C4Model.model_validate(
        {
            "system_name": "Internet Banking System",
            "system_description": "Allows customers to view their bank accounts and make payments.",
            "requirements": [
                {"id": "FR-01", "text": "View account balances", "kind": "functional"},
                {"id": "FR-02", "text": "Make payments", "kind": "functional"},
                {"id": "FR-03", "text": "Sign in", "kind": "functional"},
                {"id": "FR-04", "text": "Reset password by e-mail", "kind": "functional"},
                {
                    "id": "NFR-01",
                    "text": "Core data stays in the mainframe",
                    "kind": "non_functional",
                },
            ],
            "people": [
                {
                    "id": "customer",
                    "name": "Personal Banking Customer",
                    "description": "A customer of the bank, with personal bank accounts.",
                    "satisfies": ["FR-01", "FR-02"],
                },
            ],
            "external_systems": [
                {
                    "id": "mainframe",
                    "name": "Mainframe Banking System",
                    "description": "Stores all of the core banking information.",
                    "satisfies": ["NFR-01"],
                },
                {
                    "id": "email",
                    "name": "E-mail System",
                    "description": "The internal Microsoft Exchange e-mail system.",
                    "satisfies": ["FR-04"],
                },
            ],
            "containers": [
                {
                    "id": "web-app",
                    "name": "Web Application",
                    "type": "web_app",
                    "technology": "Java and Spring MVC",
                    "description": "Delivers the static content and the single-page application.",
                    "satisfies": ["FR-01"],
                },
                {
                    "id": "spa",
                    "name": "Single-Page Application",
                    "type": "spa",
                    "technology": "JavaScript and Angular",
                    "description": "Provides all of the banking functionality in the browser.",
                    "satisfies": ["FR-01", "FR-02"],
                },
                {
                    "id": "mobile",
                    "name": "Mobile App",
                    "type": "mobile_app",
                    "technology": "Xamarin",
                    "description": "Provides a subset of the banking functionality on mobile.",
                    "satisfies": ["FR-01"],
                },
                {
                    "id": "api",
                    "name": "API Application",
                    "type": "api",
                    "technology": "Java and Spring MVC",
                    "description": "Provides banking functionality via a JSON/HTTPS API.",
                    "satisfies": ["FR-01", "FR-02", "FR-03"],
                },
                {
                    "id": "db",
                    "name": "Database",
                    "type": "database",
                    "technology": "Oracle Database Schema",
                    "description": "Stores registration information, hashed credentials and logs.",
                    "satisfies": ["FR-03"],
                },
            ],
            "components": [
                _comp(
                    "signin",
                    "Sign In Controller",
                    "Spring MVC Rest Controller",
                    "Allows users to sign in to the Internet Banking System.",
                    ("i-signin", "Sign In API"),
                    ["FR-03"],
                ),
                _comp(
                    "accounts",
                    "Accounts Summary Controller",
                    "Spring MVC Rest Controller",
                    "Provides customers with a summary of their bank accounts.",
                    ("i-accounts", "Accounts API"),
                    ["FR-01"],
                ),
                _comp(
                    "reset",
                    "Reset Password Controller",
                    "Spring MVC Rest Controller",
                    "Allows users to reset their passwords with a single-use URL.",
                    ("i-reset", "Password Reset API"),
                    ["FR-04"],
                ),
                _comp(
                    "security",
                    "Security Component",
                    "Spring Bean",
                    "Provides functionality related to signing in and changing passwords.",
                    ("i-security", "ISecurity"),
                    ["FR-03", "FR-04"],
                ),
                _comp(
                    "facade",
                    "Mainframe Banking System Facade",
                    "Spring Bean",
                    "A facade onto the mainframe banking system.",
                    ("i-mainframe", "IMainframeFacade"),
                    ["FR-01", "NFR-01"],
                ),
                _comp(
                    "mailer",
                    "E-mail Component",
                    "Spring Bean",
                    "Sends e-mails to users.",
                    ("i-email", "IEmailSender"),
                    ["FR-04"],
                ),
            ],
            "relationships": [
                # System Context level, worded as on c4model.com.
                _rel(
                    "s1",
                    "customer",
                    "system",
                    "Views account balances, and makes payments using",
                    None,
                    satisfies=["FR-01", "FR-02"],
                ),
                _rel(
                    "s2",
                    "system",
                    "mainframe",
                    "Gets account information from, and makes payments using",
                    "XML/HTTPS",
                    satisfies=["NFR-01"],
                ),
                _rel("s3", "system", "email", "Sends e-mail using", "SMTP", satisfies=["FR-04"]),
                # Container and component level.
                _rel("r1", "customer", "web-app", "Visits bigbank.com/ib using", "HTTPS"),
                _rel(
                    "r2",
                    "customer",
                    "spa",
                    "Views account balances and makes payments using",
                    None,
                    satisfies=["FR-01", "FR-02"],
                ),
                _rel("r3", "customer", "mobile", "Views account balances using", None),
                _rel("r4", "web-app", "spa", "Delivers to the customer's web browser", "HTTPS"),
                _rel("c1", "spa", "api", "Makes API calls to", "JSON/HTTPS", satisfies=["FR-02"]),
                _rel("c2", "mobile", "api", "Makes API calls to", "JSON/HTTPS"),
                _rel(
                    "c3",
                    "api",
                    "db",
                    "Reads from and writes to",
                    "JDBC",
                    operation="reads_writes",
                    satisfies=["FR-03"],
                ),
                _rel(
                    "c4",
                    "api",
                    "mainframe",
                    "Makes API calls to",
                    "XML/HTTPS",
                    satisfies=["NFR-01"],
                ),
                _rel("c5", "api", "email", "Sends e-mail using", "SMTP", satisfies=["FR-04"]),
                _rel(
                    "r5",
                    "spa",
                    "signin",
                    "Submits sign-in requests to",
                    "JSON/HTTPS",
                    interface="i-signin",
                    satisfies=["FR-03"],
                ),
                _rel(
                    "r6",
                    "spa",
                    "accounts",
                    "Requests account summaries from",
                    "JSON/HTTPS",
                    interface="i-accounts",
                ),
                _rel(
                    "r7",
                    "mobile",
                    "accounts",
                    "Requests account summaries from",
                    "JSON/HTTPS",
                    interface="i-accounts",
                ),
                _rel(
                    "r8",
                    "spa",
                    "reset",
                    "Requests password resets from",
                    "JSON/HTTPS",
                    interface="i-reset",
                    satisfies=["FR-04"],
                ),
                _rel(
                    "r9",
                    "signin",
                    "security",
                    "Validates credentials with",
                    None,
                    interface="i-security",
                    satisfies=["FR-03"],
                ),
                _rel(
                    "r10",
                    "reset",
                    "security",
                    "Changes passwords with",
                    None,
                    interface="i-security",
                    satisfies=["FR-04"],
                ),
                _rel(
                    "r11",
                    "reset",
                    "mailer",
                    "Sends password reset e-mails with",
                    None,
                    interface="i-email",
                    satisfies=["FR-04"],
                ),
                _rel(
                    "r12",
                    "accounts",
                    "facade",
                    "Gets account summaries from",
                    None,
                    interface="i-mainframe",
                ),
                _rel(
                    "r13",
                    "security",
                    "db",
                    "Reads from and writes to",
                    "JDBC",
                    operation="reads_writes",
                    satisfies=["FR-03"],
                ),
                _rel(
                    "r14",
                    "facade",
                    "mainframe",
                    "Gets account information from",
                    "XML/HTTPS",
                    satisfies=["NFR-01"],
                ),
                _rel("r15", "mailer", "email", "Sends e-mail using", "SMTP", satisfies=["FR-04"]),
                _rel("r16", "email", "customer", "Sends e-mails to", None, satisfies=["FR-04"]),
            ],
            "unresolved": [],
            "fulfilments": [],
        }
    )


def online_store_model() -> C4Model:
    """The GeeksforGeeks Online Store: an OnlineStore subsystem with Order, Customer and Product
    components; Order uses Product and Customer, and Customer delegates account work to an
    external Account system."""

    def comp(cid: str, name: str, description: str, iface: tuple[str, str], sat: list[str]) -> dict:
        return {
            "id": cid,
            "container_id": "store",
            "name": name,
            "technology": "Java and Spring",
            "description": description,
            "satisfies": sat,
            "provides": [{"id": iface[0], "name": iface[1], "operations": ["handle(request)"]}],
        }

    return C4Model.model_validate(
        {
            "system_name": "Online Store",
            "system_description": "Lets shoppers browse products and place orders.",
            "requirements": [
                {"id": "FR-01", "text": "Browse and search products", "kind": "functional"},
                {"id": "FR-02", "text": "Place orders", "kind": "functional"},
                {"id": "FR-03", "text": "Manage customer profile", "kind": "functional"},
                {"id": "FR-04", "text": "Accounts in the account system", "kind": "functional"},
            ],
            "people": [
                {
                    "id": "shopper",
                    "name": "Shopper",
                    "description": "A customer who buys products online.",
                    "satisfies": ["FR-01", "FR-02"],
                }
            ],
            "external_systems": [
                {
                    "id": "account",
                    "name": "Account",
                    "description": "Handles customer accounts on behalf of the store.",
                    "satisfies": ["FR-04"],
                }
            ],
            "containers": [
                {
                    "id": "store",
                    "name": "OnlineStore",
                    "type": "web_app",
                    "technology": "Java and Spring",
                    "description": "The online store application.",
                    "satisfies": ["FR-01", "FR-02", "FR-03"],
                }
            ],
            "components": [
                comp(
                    "order", "Order", "Handles order operations.", ("i-order", "IOrder"), ["FR-02"]
                ),
                comp(
                    "customer",
                    "Customer",
                    "Manages customer data.",
                    ("i-customer", "ICustomer"),
                    ["FR-03"],
                ),
                comp(
                    "product",
                    "Product",
                    "Manages product information.",
                    ("i-product", "IProduct"),
                    ["FR-01"],
                ),
            ],
            "relationships": [
                _rel("s1", "shopper", "system", "Shops using", None, satisfies=["FR-01"]),
                _rel(
                    "s2",
                    "system",
                    "account",
                    "Delegates account work to",
                    "HTTPS",
                    satisfies=["FR-04"],
                ),
                _rel("c1", "shopper", "store", "Shops using", "HTTPS", satisfies=["FR-01"]),
                _rel(
                    "c2",
                    "store",
                    "account",
                    "Delegates account work to",
                    "HTTPS",
                    satisfies=["FR-04"],
                ),
                _rel(
                    "r1",
                    "shopper",
                    "order",
                    "Places orders with",
                    "HTTPS",
                    interface="i-order",
                    satisfies=["FR-02"],
                ),
                _rel(
                    "r2",
                    "shopper",
                    "product",
                    "Browses products with",
                    "HTTPS",
                    interface="i-product",
                    satisfies=["FR-01"],
                ),
                _rel(
                    "r3",
                    "order",
                    "product",
                    "Gets product data from",
                    None,
                    interface="i-product",
                    satisfies=["FR-02"],
                ),
                _rel(
                    "r4",
                    "order",
                    "customer",
                    "Links orders to customers with",
                    None,
                    interface="i-customer",
                    satisfies=["FR-02"],
                ),
                _rel(
                    "r5",
                    "customer",
                    "account",
                    "Delegates account functions to",
                    "HTTPS",
                    satisfies=["FR-04"],
                ),
            ],
            "unresolved": [],
            "fulfilments": [],
        }
    )
