CREATE TABLE customers (
	id INTEGER NOT NULL, 
	name VARCHAR(100), 
	region VARCHAR(30), 
	PRIMARY KEY (id)
);

CREATE TABLE products (
	id INTEGER NOT NULL, 
	name VARCHAR(100), 
	category VARCHAR(40), 
	unit_cost NUMERIC(14, 2), 
	PRIMARY KEY (id)
);

CREATE TABLE suppliers (
	id INTEGER NOT NULL, 
	name VARCHAR(100), 
	PRIMARY KEY (id)
);

CREATE TABLE orders (
	id INTEGER NOT NULL, 
	customer_id INTEGER, 
	ordered_at DATETIME, 
	status VARCHAR(30), 
	total NUMERIC(14, 2), 
	PRIMARY KEY (id), 
	FOREIGN KEY(customer_id) REFERENCES customers (id)
);

CREATE TABLE inventory (
	id INTEGER NOT NULL, 
	product_id INTEGER, 
	on_hand INTEGER, 
	updated_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(product_id) REFERENCES products (id)
);

CREATE TABLE purchase_orders (
	id INTEGER NOT NULL, 
	supplier_id INTEGER, 
	ordered_at DATETIME, 
	total NUMERIC(14, 2), 
	PRIMARY KEY (id), 
	FOREIGN KEY(supplier_id) REFERENCES suppliers (id)
);

CREATE TABLE order_items (
	id INTEGER NOT NULL, 
	order_id INTEGER, 
	product_id INTEGER, 
	quantity INTEGER, 
	amount NUMERIC(14, 2), 
	PRIMARY KEY (id), 
	FOREIGN KEY(order_id) REFERENCES orders (id), 
	FOREIGN KEY(product_id) REFERENCES products (id)
);

CREATE TABLE payments (
	id INTEGER NOT NULL, 
	order_id INTEGER, 
	amount NUMERIC(14, 2), 
	paid_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(order_id) REFERENCES orders (id)
);
